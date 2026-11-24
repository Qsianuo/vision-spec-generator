"""极简 JSON Schema 子集校验器（无第三方依赖）。

S1 阶段只用到 draft-2020-12 的一个受控子集：
  type / required / properties / additionalProperties / items / enum / const /
  pattern / minimum / maximum / exclusiveMinimum / exclusiveMaximum /
  minItems / maxItems / minLength / maxLength / allOf / anyOf / if-then-else / $ref(局部)

校验函数返回错误字符串列表（空列表表示通过），不做异常控制流，便于测试与报告。
未知关键字一律忽略（$schema/$id/title/description/definitions 等元信息不参与实例校验）。
"""
from __future__ import annotations

import re
from typing import Any

_SCHEMA_ANNOTATIONS = {
    "$schema", "$id", "title", "description", "definitions", "$defs",
    "default", "examples", "format",
}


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
    """按 schema 校验 instance，返回错误信息列表。"""
    if root is None:
        root = schema
    errors: list[str] = []

    # —— 局部 $ref ——
    if "$ref" in schema:
        target = _resolve_ref(schema["$ref"], root)
        # 允许 $ref 与同级关键字共存：先校验引用，再校验同级（这里只处理 ref）
        return validate(instance, target, root, path)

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
