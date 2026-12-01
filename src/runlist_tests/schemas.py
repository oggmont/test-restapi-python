"""JSON Schema validation of response bodies (draft 2020-12).

``schemas/`` holds one schema per response shape plus ``common.json`` with shared definitions.
Each file has an ``$id`` under ``https://runlist.test/schemas/``; the registry below serves them
from disk, so relative ``$ref``s (``common.json#/$defs/id``) resolve offline.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

SCHEMA_DIR = Path(__file__).parent / "schemas"
BASE_ID = "https://runlist.test/schemas/"


@cache
def registry() -> Registry:
    resources = []
    for path in sorted(SCHEMA_DIR.glob("*.json")):
        contents = json.loads(path.read_text(encoding="utf-8"))
        expected = BASE_ID + path.name
        if contents.get("$id") != expected:
            raise ValueError(f"{path.name}: $id must be {expected!r}, is {contents.get('$id')!r}")
        resources.append((expected, Resource.from_contents(contents)))
    return Registry().with_resources(resources).crawl()


def names() -> list[str]:
    """Every schema name (file name without ``.json``)."""
    return sorted(p.stem for p in SCHEMA_DIR.glob("*.json"))


@cache
def validator(name: str) -> Draft202012Validator:
    uri = BASE_ID + name.removesuffix(".json") + ".json"
    try:
        schema = registry().contents(uri)
    except LookupError:
        raise ValueError(f"Unknown schema {name!r}. Known: {', '.join(names())}") from None
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, registry=registry(), format_checker=FormatChecker())


def errors(name: str, instance: Any) -> list[str]:
    """Every violation of schema ``name`` by ``instance``, as ``$.path: message`` lines."""
    found = sorted(validator(name).iter_errors(instance), key=lambda e: list(e.absolute_path))
    return [f"{e.json_path}: {e.message}" for e in found]


def validate(name: str, instance: Any) -> None:
    """Raise ``AssertionError`` listing every violation (not only the first)."""
    problems = errors(name, instance)
    if problems:
        listed = "\n  - ".join(problems[:25])
        more = f"\n  … and {len(problems) - 25} more" if len(problems) > 25 else ""
        raise AssertionError(f"Response doesn't match schema {name!r}:\n  - {listed}{more}")
