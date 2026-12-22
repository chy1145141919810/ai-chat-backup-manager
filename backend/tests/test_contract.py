"""Keeps `frontend/src/api/types.ts` in step with the response models."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.api import schemas
from app.config import DetectedPath, SourceConfig

TYPES = Path(__file__).parents[2] / "frontend" / "src" / "api" / "types.ts"
MODELS = [
    model
    for model in vars(schemas).values()
    if isinstance(model, type)
    and issubclass(model, BaseModel)
    and model.__module__ == schemas.__name__
    and not model.__name__.startswith("_")
] + [DetectedPath, SourceConfig]


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.__name__)
def test_typescript_interface_matches(model: type[BaseModel]) -> None:
    interfaces: dict[str, set[str]] = {}
    pattern = r"export interface (\w+)(?: extends (\w+))? \{(.*?)\n\}"
    for name, parent, body in re.findall(pattern, TYPES.read_text(encoding="utf-8"), re.DOTALL):
        fields = set(re.findall(r"^  (\w+)\??:", body, re.MULTILINE))
        interfaces[name] = fields | interfaces.get(parent, set())
    assert interfaces[model.__name__] == set(model.model_fields)
