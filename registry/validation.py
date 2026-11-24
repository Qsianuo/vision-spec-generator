"""Registry 数据加载与一致性校验（单一真源逻辑）。

gen_registry.py（门禁）与 tests/test_registry.py 共用本模块，避免两处各写一份校验。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .schema_validator import validate as validate_schema

SCHEMA_VERSION = "0.7.0-s1"

DATA_FILES = {
    "light_types": "light_types.json",
    "light_models": "light_models.json",
    "lab_instances": "lab_instances.json",
    "spectral_curves": "spectral_curves.json",
}

SCHEMA_FILES = {
    "light_types": "light_type.schema.json",
    "light_models": "light_model.schema.json",
    "lab_instances": "lab_instance.schema.json",
    "spectral_curves": "spectral_curve.schema.json",
}

# C 级模型必须逐字段为 null 的“绝对量 / 未标定”字段。
ABSOLUTE_NULL_PATHS = (
    "geometry",
    "radiometry.flux_lm",
    "radiometry.radiance",
    "radiometry.illuminance_lux",
    "radiometry.calibration",
    "optical.photometry.table",
    "optical.polarization.extinction_ratio",
)

_MM_SUFFIX = re.compile(r"_mm2?$")


def get_path(obj: Any, dotted: str) -> Any:
    """按 "a.b.c" 取值，缺失返回 None。"""
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def load_data(data_dir: Path | str) -> dict[str, Any]:
    """读取四份 JSON，返回统一 dict。"""
    data_dir = Path(data_dir)
    data: dict[str, Any] = {"schema_version": SCHEMA_VERSION}
    versions = set()
    for key, filename in DATA_FILES.items():
        payload = json.loads((data_dir / filename).read_text(encoding="utf-8"))
        versions.add(payload.get("schema_version"))
        data[key] = payload[key]
    if len(versions) != 1:
        raise ValueError(f"四份数据的 schema_version 不一致：{sorted(versions)}")
    data["schema_version"] = versions.pop()
    if data["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"schema_version 期望 {SCHEMA_VERSION}，实际 {data['schema_version']}")
    return data


def load_schemas(schema_dir: Path | str) -> dict[str, dict]:
    """读取四份 JSON Schema。"""
    schema_dir = Path(schema_dir)
    return {key: json.loads((schema_dir / name).read_text(encoding="utf-8"))
            for key, name in SCHEMA_FILES.items()}


def _iter_unit_kind_objects(node: Any):
    """递归产出所有含 unit_kind 的 dict（geometry / mount_point 等）。"""
    if isinstance(node, dict):
        if "unit_kind" in node:
            yield node
        for v in node.values():
            yield from _iter_unit_kind_objects(v)
    elif isinstance(node, list):
        for v in node:
            yield from _iter_unit_kind_objects(v)


def _check_unique(items: list[dict], key: str, label: str) -> list[str]:
    seen: dict[Any, int] = {}
    errors = []
    for i, item in enumerate(items):
        v = item.get(key)
        if v in seen:
            errors.append(f"{label}.{key} 重复：{v!r}（索引 {seen[v]} 与 {i}）")
        else:
            seen[v] = i
    return errors


def validate_schema_layer(data: dict, schemas: dict) -> list[str]:
    """逐实体按 JSON Schema 校验。"""
    errors: list[str] = []
    for key in ("light_types", "light_models", "lab_instances", "spectral_curves"):
        for i, item in enumerate(data[key]):
            errors.extend(
                f"{key}[{i}] {e}"
                for e in validate_schema(item, schemas[key], schemas[key])
            )
    return errors


def validate_consistency(data: dict) -> list[str]:
    """跨实体一致性 + 真实性 + 单位语义 + 默认值范围。”"""
    errors: list[str] = []
    types = data["light_types"]
    models = data["light_models"]
    instances = data["lab_instances"]

    # 1) 主键唯一
    errors += _check_unique(types, "type_id", "light_types")
    errors += _check_unique(models, "model_id", "light_models")
    errors += _check_unique(instances, "instance_id", "lab_instances")
    errors += _check_unique(data["spectral_curves"], "curve_id", "spectral_curves")

    type_ids = {t["type_id"] for t in types}
    model_by_id = {m["model_id"]: m for m in models}
    type_by_id = {t["type_id"]: t for t in types}

    # 2) LightModel.type_id 外键
    for m in models:
        if m["type_id"] not in type_ids:
            errors.append(f"light_models[{m['model_id']}] type_id 外键缺失：{m['type_id']}")

    # 3) LabInstance.model_id 外键 + mount_type 合法
    for inst in instances:
        model = model_by_id.get(inst["model_id"])
        if model is None:
            errors.append(f"lab_instances[{inst['instance_id']}] model_id 外键缺失：{inst['model_id']}")
            continue
        owner = type_by_id.get(model["type_id"])
        if owner and inst["mount_type"] not in owner["allowed_install_types"]:
            errors.append(
                f"lab_instances[{inst['instance_id']}] mount_type={inst['mount_type']} "
                f"不在类型 {owner['type_id']} 允许集合 {owner['allowed_install_types']} 内"
            )

    # 4)+5) reality_level 规则 + C 级绝对量逐字段 null
    for m in models:
        level = m["reality_level"]
        if level == "C":
            for path in ABSOLUTE_NULL_PATHS:
                if get_path(m, path) is not None:
                    errors.append(f"light_models[{m['model_id']}] C 级字段 {path} 必须为 null")
        elif level == "A":
            for field in ("vendor", "model_name", "revision", "datasheet_ref"):
                if not m.get(field):
                    errors.append(f"light_models[{m['model_id']}] A 级缺 {field}")
            if m.get("geometry") is None:
                errors.append(f"light_models[{m['model_id']}] A 级必须有 geometry")
            if m.get("radiometry", {}).get("calibration") is None:
                errors.append(f"light_models[{m['model_id']}] A 级绝对量缺 calibration")
        elif level == "B":
            approx = m.get("approximation") or {}
            if not approx.get("method") or not approx.get("failure_boundary"):
                errors.append(f"light_models[{m['model_id']}] B 级需 approximation.method/failure_boundary")

    # 6) 几何单位语义
    for obj in _iter_unit_kind_objects(data):
        kind = obj.get("unit_kind")
        if kind == "illustrative":
            for k in obj:
                if _MM_SUFFIX.search(k):
                    errors.append(f"illustrative 几何字段名不得带 _mm：{k!r}（{obj.get('note', '')}）")
        elif kind == "measured_mm":
            for k, v in obj.items():
                if not isinstance(v, (int, float)) or isinstance(v, bool):
                    continue
                if k.endswith("_count") or k in ("count", "led_count"):
                    continue  # 计数不是尺寸
                if not _MM_SUFFIX.search(k):
                    errors.append(f"measured_mm 数值字段必须带 _mm 后缀：{k!r}")
        elif kind is not None:
            errors.append(f"未知 unit_kind：{kind!r}")

    # measured_mm 只能在 A 级 model.geometry 上使用
    for m in models:
        geo = m.get("geometry")
        if isinstance(geo, dict) and geo.get("unit_kind") == "measured_mm" and m["reality_level"] != "A":
            errors.append(f"light_models[{m['model_id']}] measured_mm 几何但 reality_level!=A")

    # 7) 安装默认值落在 allowed 范围
    for inst in instances:
        checks = (
            ("default_h_mm", "allowed_h_range_mm"),
            ("default_tilt_deg", "allowed_tilt_range_deg"),
            ("default_azimuth_deg", "allowed_azimuth_range_deg"),
        )
        for dkey, rkey in checks:
            rng = inst[rkey]
            lo, hi = rng[0], rng[1]
            if lo > hi:
                errors.append(f"lab_instances[{inst['instance_id']}] {rkey} 下界 > 上界：{rng}")
            val = inst[dkey]
            if not (lo <= val <= hi):
                errors.append(
                    f"lab_instances[{inst['instance_id']}] {dkey}={val} 超出 {rkey}={rng}"
                )

    return errors


def validate_correspondence(data: dict) -> list[str]:
    """8 类型 / 8 型号 / 8 实例一一对应（每个类型恰一个 model、一个 instance）。"""
    errors: list[str] = []
    types = data["light_types"]
    models = data["light_models"]
    instances = data["lab_instances"]
    if not (len(types) == len(models) == len(instances)):
        errors.append(f"数量不等：types={len(types)} models={len(models)} instances={len(instances)}")

    models_by_type: dict[str, list[str]] = {}
    for m in models:
        models_by_type.setdefault(m["type_id"], []).append(m["model_id"])
    for t in types:
        got = models_by_type.get(t["type_id"], [])
        if len(got) != 1:
            errors.append(f"类型 {t['type_id']} 应恰有 1 个 model，实际 {got}")

    model_ids = {m["model_id"] for m in models}
    inst_by_model: dict[str, list[str]] = {}
    for inst in instances:
        inst_by_model.setdefault(inst["model_id"], []).append(inst["instance_id"])
    for model_id in model_ids:
        got = inst_by_model.get(model_id, [])
        if len(got) != 1:
            errors.append(f"model {model_id} 应恰有 1 个 instance，实际 {got}")

    # UNVERIFIED 占位模型命名约定
    for m in models:
        expected = f"UNVERIFIED::{m['type_id']}"
        if m["model_id"] != expected:
            errors.append(f"占位 model_id 命名应为 {expected}，实际 {m['model_id']}")

    return errors


def validate_all(data: dict, schemas: dict) -> list[str]:
    """全套校验：schema + 一致性 + 一一对应。"""
    return validate_schema_layer(data, schemas) + validate_consistency(data) + validate_correspondence(data)
