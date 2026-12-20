"""JSON Schema による検証。

スキーマは `schemas/*.schema.json` に置き、ファイル名を `$id` にする。
別のスキーマはファイル名で参照する（例: `toggles.schema.json#/$defs/all_partial`）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from alzkit.problems import Problem


def load_schemas(schemas_dir: Path) -> dict[str, dict[str, Any]]:
    """`schemas_dir` の全スキーマを、ファイル名をキーにして読む。"""
    schemas: dict[str, dict[str, Any]] = {}
    for path in sorted(schemas_dir.glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        if schema.get("$id") != path.name:
            raise ValueError(f"{path.name}: $id はファイル名と同じにしてください")
        Draft202012Validator.check_schema(schema)
        schemas[path.name] = schema
    return schemas


def build_validator(name: str, schemas_dir: Path) -> Draft202012Validator:
    schemas = load_schemas(schemas_dir)
    if name not in schemas:
        raise KeyError(f"スキーマ {name} が {schemas_dir} にありません")
    registry = Registry().with_resources(
        (schema_name, Resource.from_contents(schema)) for schema_name, schema in schemas.items()
    )
    return Draft202012Validator(schemas[name], registry=registry)


def validate(instance: Any, name: str, schemas_dir: Path, source: str) -> list[Problem]:
    """`instance` をスキーマ `name` で検証し、違反を位置の順に返す。

    文は、jsonschema の文（英語）をそのまま使う。日本語と英語で同じ。
    """
    validator = build_validator(name, schemas_dir)
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(map(str, e.absolute_path)))
    return [
        Problem(
            source=source,
            location="/" + "/".join(str(part) for part in error.absolute_path),
            message=error.message,
            english=error.message,
        )
        for error in errors
    ]
