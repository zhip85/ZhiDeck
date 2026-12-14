#!/usr/bin/env python3
"""Validate a scene-pack author's offline review files."""

import argparse
import json
import re
import sys
from pathlib import Path

IDENTIFIER = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", re.ASCII)
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
MANIFEST_KEYS = {
    "format_version", "namespace", "scene_id", "version", "title", "prompt",
    "inputs", "outputs", "tools", "knowledge", "steps", "review_cases",
}


def require(condition, field, message):
    if not condition:
        raise ValueError(f"{field}: {message}")


def identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def unique_identifiers(values, field, *, required=False):
    require(isinstance(values, list) and (values or not required), field, "expected a list of identifiers")
    require(all(map(identifier, values)), field, "use lowercase hyphenated identifiers")
    require(len(set(values)) == len(values), field, "duplicate identifier")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, key, "duplicate JSON key")
        result[key] = value
    return result


def validate(pack):
    manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    require(isinstance(manifest, dict) and set(manifest) == MANIFEST_KEYS, "manifest", "unexpected or missing fields")
    require(type(manifest["format_version"]) is int and manifest["format_version"] == 1,
            "format_version", "expected integer 1")
    for field in ("namespace", "scene_id"):
        require(identifier(manifest[field]), field, "use a lowercase hyphenated identifier")
    version = manifest["version"]
    require(isinstance(version, str) and VERSION.fullmatch(version), "version", "use MAJOR.MINOR.PATCH")
    require(nonempty_text(manifest["title"]), "title", "required")
    require(manifest["prompt"] == "prompt.md", "prompt", "expected prompt.md")
    prompt = pack / "prompt.md"
    require(not prompt.is_symlink() and nonempty_text(prompt.read_text(encoding="utf-8")),
            "prompt", "expected a nonempty local file")

    unique_identifiers(manifest["inputs"], "inputs", required=True)
    unique_identifiers(manifest["outputs"], "outputs", required=True)
    unique_identifiers(manifest["knowledge"], "knowledge")
    tools = manifest["tools"]
    require(isinstance(tools, dict), "tools", "expected a map from tool identifier to confirmation level")
    for name, level in tools.items():
        require(identifier(name) and level in ("L0", "L1", "L2"), f"tools.{name}",
                "expected a valid identifier and confirmation level L0, L1 or L2")

    steps = manifest["steps"]
    require(isinstance(steps, list) and steps, "steps", "expected at least one step")
    step_ids = []
    for index, step in enumerate(steps):
        field = f"steps[{index}]"
        require(isinstance(step, dict), field, "expected an object")
        kind = step.get("kind")
        require(kind in ("tool", "retrieve", "respond"), field, "unknown step kind")
        if kind == "respond":
            require(set(step) == {"id", "kind"} and index == len(steps) - 1,
                    field, "respond must be the last step and have no ref")
        else:
            allowed = tools if kind == "tool" else manifest["knowledge"]
            ref = step.get("ref")
            require(set(step) == {"id", "kind", "ref"} and identifier(ref) and ref in allowed,
                    field, "ref must name a declared tool or knowledge source of the same kind")
        step_ids.append(step.get("id"))
    unique_identifiers(step_ids, "steps.ids")
    require(steps[-1]["kind"] == "respond", "steps", "final respond step required")

    cases = manifest["review_cases"]
    require(isinstance(cases, list) and cases, "review_cases", "expected at least one review case")
    names = set()
    for index, case in enumerate(cases):
        field = f"review_cases[{index}]"
        require(isinstance(case, dict) and set(case) == {"name", "input", "expected"},
                field, "expected name, input and expected")
        require(nonempty_text(case["name"]) and nonempty_text(case["expected"]), field, "name and expected are required")
        name = case["name"].strip()
        require(name not in names, field, "duplicate case name")
        names.add(name)
        inputs = case["input"]
        require(isinstance(inputs, dict) and set(inputs) == set(manifest["inputs"])
                and all(map(nonempty_text, inputs.values())), field,
                "input must supply a nonempty string for every declared field")

    return f"{manifest['namespace']}/{manifest['scene_id']}@{version}, {len(steps)} steps, {len(cases)} review cases"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packs", nargs="+", type=Path, help="directories containing manifest.json and prompt.md")
    args = parser.parse_args()
    failed = False
    for pack in args.packs:
        try:
            print(f"OK {pack}: {validate(pack)}")
        except (ValueError, OSError) as error:
            print(f"INVALID {pack}: {error}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
