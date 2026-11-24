"""Light Registry 只读加载器。

数据源：registry/data/*.json（人工维护的真源）→ 经 scripts/gen_registry.py 生成
registry/_generated.py（派生模块，含规范化后的 BUNDLE）。本加载器把 BUNDLE 冻结成
不可变结构：frozen dataclass + MappingProxyType + tuple，任何写入都会抛错。
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping

from . import _generated

REGISTRY_VERSION = _generated.REGISTRY_VERSION


class UnknownTypeError(KeyError):
    """未知类型/型号/实例。禁止静默回退到 RS。"""


def _freeze(value: Any) -> Any:
    """递归冻结：dict→MappingProxyType，list→tuple。"""
    if isinstance(value, dict):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value


@dataclass(frozen=True)
class LightType:
    type_id: str
    form_label: str
    shape: str
    emitting_semantics: str
    allowed_install_types: tuple[str, ...]
    geometry_template: Mapping[str, Any]
    photometry_default: str
    reality_level: str
    note: str | None = None


@dataclass(frozen=True)
class LightModel:
    model_id: str
    type_id: str
    vendor: str | None
    model_name: str | None
    revision: str | None
    datasheet_ref: str | None
    reality_level: str
    geometry: Any
    emitting_surface: Mapping[str, Any]
    optical: Mapping[str, Any]
    radiometry: Mapping[str, Any]
    spectral: Mapping[str, Any]
    evidence: Mapping[str, Any]
    field_status: Mapping[str, Any]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class LabInstance:
    instance_id: str
    model_id: str
    mount_type: str
    mount_point: Mapping[str, Any]
    baseline_orientation: Mapping[str, Any]
    allowed_h_range_mm: tuple[float, float]
    allowed_tilt_range_deg: tuple[float, float]
    allowed_azimuth_range_deg: tuple[float, float]
    default_h_mm: float
    default_tilt_deg: float
    default_azimuth_deg: float
    power_channel: int | None
    enabled_default: bool
    reality_level: str
    pending_review: tuple[str, ...] = ()
    note: str | None = None


@dataclass(frozen=True)
class Registry:
    version: str
    types: Mapping[str, LightType]
    models: Mapping[str, LightModel]
    instances: Mapping[str, LabInstance]
    curves: tuple[Any, ...]

    def get_type(self, type_id: str) -> LightType:
        try:
            return self.types[type_id]
        except KeyError as exc:
            raise UnknownTypeError(f"未知光源类型：{type_id!r}") from exc

    def get_model(self, model_id: str) -> LightModel:
        try:
            return self.models[model_id]
        except KeyError as exc:
            raise UnknownTypeError(f"未知光源型号：{model_id!r}") from exc

    def get_instance(self, instance_id: str) -> LabInstance:
        try:
            return self.instances[instance_id]
        except KeyError as exc:
            raise UnknownTypeError(f"未知安装实例：{instance_id!r}") from exc


def _make_type(d: dict) -> LightType:
    return LightType(
        type_id=d["type_id"],
        form_label=d["form_label"],
        shape=d["shape"],
        emitting_semantics=d["emitting_semantics"],
        allowed_install_types=tuple(d["allowed_install_types"]),
        geometry_template=_freeze(d["geometry_template"]),
        photometry_default=d["photometry_default"],
        reality_level=d["reality_level"],
        note=d.get("note"),
    )


def _make_model(d: dict) -> LightModel:
    return LightModel(
        model_id=d["model_id"],
        type_id=d["type_id"],
        vendor=d.get("vendor"),
        model_name=d.get("model_name"),
        revision=d.get("revision"),
        datasheet_ref=d.get("datasheet_ref"),
        reality_level=d["reality_level"],
        geometry=_freeze(d.get("geometry")),
        emitting_surface=_freeze(d["emitting_surface"]),
        optical=_freeze(d["optical"]),
        radiometry=_freeze(d["radiometry"]),
        spectral=_freeze(d["spectral"]),
        evidence=_freeze(d.get("evidence", {})),
        field_status=_freeze(d.get("field_status", {})),
        warnings=tuple(d.get("warnings", [])),
    )


def _make_instance(d: dict) -> LabInstance:
    return LabInstance(
        instance_id=d["instance_id"],
        model_id=d["model_id"],
        mount_type=d["mount_type"],
        mount_point=_freeze(d["mount_point"]),
        baseline_orientation=_freeze(d["baseline_orientation"]),
        allowed_h_range_mm=tuple(d["allowed_h_range_mm"]),
        allowed_tilt_range_deg=tuple(d["allowed_tilt_range_deg"]),
        allowed_azimuth_range_deg=tuple(d["allowed_azimuth_range_deg"]),
        default_h_mm=d["default_h_mm"],
        default_tilt_deg=d["default_tilt_deg"],
        default_azimuth_deg=d["default_azimuth_deg"],
        power_channel=d.get("power_channel"),
        enabled_default=d["enabled_default"],
        reality_level=d["reality_level"],
        pending_review=tuple(d.get("pending_review", [])),
        note=d.get("note"),
    )


def build_registry(bundle: Mapping[str, Any]) -> Registry:
    """把 BUNDLE（普通 dict/list）构建成冻结的 Registry。"""
    types = {t["type_id"]: _make_type(t) for t in bundle["light_types"]}
    models = {m["model_id"]: _make_model(m) for m in bundle["light_models"]}
    instances = {i["instance_id"]: _make_instance(i) for i in bundle["lab_instances"]}
    curves = tuple(_freeze(c) for c in bundle["spectral_curves"])
    return Registry(
        version=bundle["schema_version"],
        types=MappingProxyType(types),
        models=MappingProxyType(models),
        instances=MappingProxyType(instances),
        curves=curves,
    )


_REGISTRY: Registry | None = None


def load_registry() -> Registry:
    """加载并缓存全局 Registry（只读）。"""
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = build_registry(_generated.BUNDLE)
    return _REGISTRY


def get_registry() -> Registry:
    return load_registry()


def get_type(type_id: str) -> LightType:
    return load_registry().get_type(type_id)


def get_model(model_id: str) -> LightModel:
    return load_registry().get_model(model_id)


def get_instance(instance_id: str) -> LabInstance:
    return load_registry().get_instance(instance_id)
