"""极简 JSON Schema 子集校验器（无第三方依赖）。

S1 阶段只用到 draft-2020-12 的一个受控子集：
  type / required / properties / additionalProperties / items / enum / const /
  pattern / minimum / maximum / exclusiveMinimum / exclusiveMaximum /
  minItems / maxItems / minLength / maxLength / allOf / anyOf / if-then-else / $ref(局部)

校验函数返回错误字符串列表（空列表表示通过），不做异常控制流，便于测试与报告。

v0.7.0 S1 收尾修订：
  1. `$ref` 不再提前 return：引用目标与 `$ref` 同级关键字合并（同级优先覆盖），
     再走完整 validate() 流程，同级 minimum / maxItems / if-then 等约束不再被丢弃。
  2. 未知关键字不再静默忽略：既非受支持关键字也非注解的关键字一律报错，
     防止 `requried` / `minmum` 之类拼写错误让门禁形同虚设。
"""
from __future__ import annotations

import re
from typing import Any

# 参与实例校验的受支持关键字。
SUPPORTED_KEYWORDS = frozenset({
    "type", "required", "properties", "additionalProperties", "items",
    "enum", "const", "pattern", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "minItems", "maxItems",
    "minLength", "maxLength", "allOf", "anyOf", "if", "then", "else", "$ref",
})

# 注解 / 元信息：不参与实例校验，出现即跳过（但必须是已知关键字）。
SCHEMA_ANNOTATIONS = frozenset({
    "$schema", "$id", "title", "description", "definitions", "$defs",
    "default", "examples", "format",
})

# 容器关键字：只装子 schema 定义，仅在 root 允许，绝不拿去校验实例。
CONTAINER_KEYWORDS = frozenset({"definitions", "$defs"})

_SUBSCHEMA_MAP_KEYS = ("properties", "definitions", "$defs")
_SUBSCHEMA_DICT_KEYS = ("if", "then", "else")
_SUBSCHEMA_LIST_KEYS = ("allOf", "anyOf")


def schema_keyword_errors(schema: dict, *, is_root: bool, path: str = "$") -> list[str]:
    """检查单层 schema 的关键字合法性。

    Args:
        schema: 当前层 schema dict。
        is_root: 当前层是否为整份 schema 的根（容器关键字仅 root 允许）。
        path: 实例路径，用于错误信息定位。

    Returns:
        错误字符串列表；空列表表示该层关键字全部合法。
    """
    errors: list[str] = []
    for key in schema:
        if key in SUPPORTED_KEYWORDS:
            continue
        if key in SCHEMA_ANNOTATIONS:
            if key in CONTAINER_KEYWORDS and not is_root:
                errors.append(f"{path}: 容器关键字 '{key}' 仅允许在 root 定义")
            continue
        errors.append(f"{path}: 未知 schema 关键字 '{key}'")
    return errors


def scan_schema_keywords(schema: dict, path: str = "$", _is_root: bool = True) -> list[str]:
    """递归全树静态扫描 schema 定义本身，返回所有非法关键字错误。

    供门禁与测试自检「schema 文件写得对不对」，与实例数据无关。
    properties / definitions / $defs 的键是字段名而非关键字，需下钻一层。
    """
    errors = schema_keyword_errors(schema, is_root=_is_root, path=path)
    for key, value in schema.items():
        if key in _SUBSCHEMA_MAP_KEYS and isinstance(value, dict):
            for name, sub in value.items():
                if isinstance(sub, dict):
                    errors.extend(scan_schema_keywords(sub, f"{path}.{key}[{name!r}]", False))
        elif key == "items":
            if isinstance(value, dict):
                errors.extend(scan_schema_keywords(value, f"{path}.items", False))
            elif isinstance(value, list):
                for i, sub in enumerate(value):
                    if isinstance(sub, dict):
                        errors.extend(scan_schema_keywords(sub, f"{path}.items[{i}]", False))
        elif key in _SUBSCHEMA_DICT_KEYS and isinstance(value, dict):
            errors.extend(scan_schema_keywords(value, f"{path}.{key}", False))
        elif key in _SUBSCHEMA_LIST_KEYS and isinstance(value, list):
            for i, sub in enumerate(value):
                if isinstance(sub, dict):
                    errors.extend(scan_schema_keywords(sub, f"{path}.{key}[{i}]", False))
    return errors


def _resolve_ref(ref: str, root: dict) -> dict:
    """只支持局部引用 "#/definitions/x" 与 "#/$defs/x"。"""
    if not ref.startswith("#/"):
        raise ValueError(f"仅支持局部 $ref，收到：{ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        if part not in node:
            raise ValueError(f"$ref 无法解析：{ref}")
        node = node[part]
    return node


def _type_ok(instance: Any, wanted: str) -> bool:
    if wanted == "object":
        return isinstance(instance, dict)
    if wanted == "array":
        return isinstance(instance, list)
    if wanted == "string":
        return isinstance(instance, str)
    if wanted == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if wanted == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if wanted == "boolean":
        return isinstance(instance, bool)
    if wanted == "null":
        return instance is None
    raise ValueError(f"未知 type：{wanted}")


def validate(instance: Any, schema: dict, root: dict | None = None, path: str = "$") -> list[str]:
    """按 schema 校验 instance，返回错误信息列表。

    `$ref` 展开为「引用目标 + 同级关键字」的合并对象（同级优先覆盖），随后继续
    走完整校验流程；合并对象已剔除本次解析的 `$ref`，并以 seen_refs 兜底
    阻止循环引用导致的无限递归。
    """
    if root is None:
        root = schema
    errors: list[str] = []
    if not isinstance(schema, dict):
        return [f"{path}: schema 必须是对象，实际 {type(schema).__name__}"]

    # 合并会生成新 dict，容器关键字的 root 判定必须在合并前记录。
    is_root_schema = schema is root

    # —— 局部 $ref 展开（同级优先覆盖，不提前 return）——
    seen_refs: set[str] = set()
    while "$ref" in schema:
        ref = schema["$ref"]
        if not isinstance(ref, str):
            errors.append(f"{path}: $ref 必须是字符串，实际 {ref!r}")
            return errors
        if ref in seen_refs:
            errors.append(f"{path}: $ref 循环引用：{ref}")
            return errors
        seen_refs.add(ref)
        try:
            target = _resolve_ref(ref, root)
        except ValueError as exc:
            errors.append(f"{path}: {exc}")
            return errors
        if not isinstance(target, dict):
            errors.append(f"{path}: $ref 目标不是 schema 对象：{ref}")
            return errors
        siblings = {k: v for k, v in schema.items() if k != "$ref"}
        merged = dict(target)
        merged.update(siblings)  # 同级关键字覆盖引用目标，其余叠加
        schema = merged           # 不含本次 $ref，继续完整流程

    # —— 关键字白名单（未知关键字 / 容器位置错误）——
    errors.extend(schema_keyword_errors(schema, is_root=is_root_schema, path=path))

    # —— type ——
    if "type" in schema:
        wanted = schema["type"]
        wanted_list = wanted if isinstance(wanted, list) else [wanted]
        if not any(_type_ok(instance, t) for t in wanted_list):
            errors.append(f"{path}: 期望类型 {wanted_list}，实际 {type(instance).__name__}")
            return errors

    # —— const ——
    if "const" in schema:
        if instance != schema["const"]:
            errors.append(f"{path}: 期望常量 {schema['const']!r}，实际 {instance!r}")

    # —— enum ——
    if "enum" in schema:
        if instance not in schema["enum"]:
            errors.append(f"{path}: 值 {instance!r} 不在枚举 {schema['enum']!r} 中")

    # —— 字符串 ——
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: 字符串长度 {len(instance)} < minLength {schema['minLength']}")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append(f"{path}: 字符串长度 {len(instance)} > maxLength {schema['maxLength']}")
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            errors.append(f"{path}: 字符串 {instance!r} 不匹配 pattern {schema['pattern']!r}")

    # —— 数值 ——
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: {instance} < minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: {instance} > maximum {schema['maximum']}")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: {instance} <= exclusiveMinimum {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: {instance} >= exclusiveMaximum {schema['exclusiveMaximum']}")

    # —— 数组 ——
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: 元素数 {len(instance)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: 元素数 {len(instance)} > maxItems {schema['maxItems']}")
        if "items" in schema:
            for i, item in enumerate(instance):
                errors.extend(validate(item, schema["items"], root, f"{path}[{i}]"))

    # —— 对象 ——
    if isinstance(instance, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: 缺少必填字段 {key!r}")
        if schema.get("additionalProperties") is False:
            allowed = set(props.keys())
            for key in instance:
                if key not in allowed:
                    errors.append(f"{path}: 不允许的字段 {key!r}")
        for key, sub in props.items():
            if key in instance:
                errors.extend(validate(instance[key], sub, root, f"{path}.{key}"))

    # —— 组合关键字 ——
    if "allOf" in schema:
        for i, sub in enumerate(schema["allOf"]):
            errors.extend(validate(instance, sub, root, f"{path}(allOf[{i}])"))
    if "anyOf" in schema:
        branch_errors = [validate(instance, sub, root, path) for sub in schema["anyOf"]]
        if all(branch_errors):
            errors.append(f"{path}: anyOf 全部失败：{branch_errors}")
    if "if" in schema:
        cond = validate(instance, schema["if"], root, path)
        if not cond:
            if "then" in schema:
                errors.extend(validate(instance, schema["then"], root, path))
        elif "else" in schema:
            errors.extend(validate(instance, schema["else"], root, path))

    return errors
