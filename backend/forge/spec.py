"""The DesignSpec is the single source of truth for a design. Everything — viewer mesh,
analysis, STL, STEP, PDF — is derived deterministically from a validated spec."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field, field_validator

from .materials import MATERIALS
from .templates import TEMPLATES, Template

SPEC_VERSION = 1


class DesignSpec(BaseModel):
    spec_version: int = SPEC_VERSION
    template: str
    name: str = Field(default="Untitled part", max_length=120)
    material: str = "pla"
    units: str = "mm"
    params: dict[str, float | int | bool | str] = Field(default_factory=dict)
    features: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("template")
    @classmethod
    def _tpl(cls, v: str) -> str:
        if v not in TEMPLATES:
            raise ValueError(f"Unknown template '{v}'. Supported: {', '.join(TEMPLATES)}")
        return v

    @field_validator("material")
    @classmethod
    def _mat(cls, v: str) -> str:
        if v not in MATERIALS:
            raise ValueError(f"Unknown material '{v}'. Supported: {', '.join(MATERIALS)}")
        return v

    @field_validator("units")
    @classmethod
    def _units(cls, v: str) -> str:
        if v != "mm":
            raise ValueError("Specs are stored in millimetres; convert at the UI layer.")
        return v


@dataclass
class ResolvedDesign:
    spec: DesignSpec
    template: Template
    params: dict[str, Any]
    features: list[Any] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def canonical(self) -> dict:
        """Spec with every parameter explicit (defaults filled in)."""
        d = self.spec.model_dump()
        d["params"] = dict(self.params)
        return d


def resolve(spec: DesignSpec | dict) -> ResolvedDesign:
    if isinstance(spec, dict):
        spec = DesignSpec.model_validate(spec)
    tpl = TEMPLATES[spec.template]
    params, errors = tpl.resolve(spec.params)
    feats: list[Any] = []
    if getattr(tpl, "supports_features", False):
        feats, ferr = tpl.parse_features(spec.features)
        errors += ferr
        if not ferr and not errors:
            errors += tpl.validate_features(params, feats)
    elif spec.features:
        errors.append(f"{tpl.name} does not take free-form features; edit its parameters instead.")
    return ResolvedDesign(spec, tpl, params, feats, errors)


def spec_hash(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()[:16]


def default_spec(template_id: str) -> dict:
    tpl = TEMPLATES[template_id]
    return DesignSpec(template=template_id, name=tpl.name, material=tpl.default_material,
                      params=tpl.defaults()).model_dump()
