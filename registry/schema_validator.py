"""极简 JSON Schema 子集校验器（无第三方依赖）。

S1 阶段只用到 draft-2020-12 的一个受控子集：
  type / required / properties / additionalProperties / items / enum / const /
  pattern / minimum / maximum / exclusiveMinimum / exclusiveMaximum /
  minItems / maxItems / minLength / maxLength / allOf / anyOf / if-then-else / $ref(局部) /
  patternProperties（用于「按字段名形态约束取值」，如 A 级实测几何的 *_mm 尺寸字段）/
  not / propertyNames（组合起来可表达「至少存在一个匹配某模式的属性名」）

校验函数返回错误字符串列表（空列表表示通过），不做异常控制流，便于测试与报告。

v0.7.0 S1 收尾修订：
  1. `$ref` 采用**合取**语义：引用目标与各级 $ref 的同级约束各成一个 layer，
     对 instance 逐层执行完整校验并汇总全部错误。任何同名约束都必须同时满足，
     同级约束不得放宽目标约束（如目标 maxItems=8、同级 maxItems=10，长度 9 仍报错）。
  2. 未知关键字不再静默忽略：既非受支持关键字也非注解的关键字一律报错，
     防止 `requried` / `minmum` 之类拼写错误让门禁形同虚设。
"""
from __future__ import annotations

import re
from typing import Any

# 参与实例校验的受支持关键字。
SUPPORTED_KEYWORDS = frozenset({
    "type", "required", "properties", "additionalProperties", "patternProperties",
    "propertyNames", "not", "items", "enum", "const", "pattern", "minimum", "maximum",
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
_SUBSCHEMA_DICT_KEYS = ("if", "then", "else", "not", "propertyNames")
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
        elif key == "patternProperties" and isinstance(value, dict):
            # 键是正则模式（不是字段名），值是子 schema
            for pattern, sub in value.items():
                if isinstance(sub, dict):
                    errors.extend(
                        scan_schema_keywords(sub, f"{path}.patternProperties[{pattern!r}]", False)
                    )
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


def _validate_layer(instance: Any, layer: dict, root: dict, path: str,
                    is_root_layer: bool) -> list[str]:
    """对单个 schema layer 执行完整校验主体，返回该层的错误列表。

    合取语义的关键：引用目标与各级同级约束各自成层，本函数被逐层调用，
    外层汇总全部错误，因此任何一层都不能被另一层覆盖或放宽。
    """
    errors: list[str] = schema_keyword_errors(layer, is_root=is_root_layer, path=path)

    # —— type ——
    if "type" in layer:
        wanted = layer["type"]
        wanted_list = wanted if isinstance(wanted, list) else [wanted]
        if not any(_type_ok(instance, t) for t in wanted_list):
            errors.append(f"{path}: 期望类型 {wanted_list}，实际 {type(instance).__name__}")
            return errors

    # —— const ——
    if "const" in layer:
        if instance != layer["const"]:
            errors.append(f"{path}: 期望常量 {layer['const']!r}，实际 {instance!r}")

    # —— enum ——
    if "enum" in layer:
        if instance not in layer["enum"]:
            errors.append(f"{path}: 值 {instance!r} 不在枚举 {layer['enum']!r} 中")

    # —— 字符串 ——
    if isinstance(instance, str):
        if "minLength" in layer and len(instance) < layer["minLength"]:
            errors.append(f"{path}: 字符串长度 {len(instance)} < minLength {layer['minLength']}")
        if "maxLength" in layer and len(instance) > layer["maxLength"]:
            errors.append(f"{path}: 字符串长度 {len(instance)} > maxLength {layer['maxLength']}")
        if "pattern" in layer and re.search(layer["pattern"], instance) is None:
            errors.append(f"{path}: 字符串 {instance!r} 不匹配 pattern {layer['pattern']!r}")

    # —— 数值 ——
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in layer and instance < layer["minimum"]:
            errors.append(f"{path}: {instance} < minimum {layer['minimum']}")
        if "maximum" in layer and instance > layer["maximum"]:
            errors.append(f"{path}: {instance} > maximum {layer['maximum']}")
        if "exclusiveMinimum" in layer and instance <= layer["exclusiveMinimum"]:
            errors.append(f"{path}: {instance} <= exclusiveMinimum {layer['exclusiveMinimum']}")
        if "exclusiveMaximum" in layer and instance >= layer["exclusiveMaximum"]:
            errors.append(f"{path}: {instance} >= exclusiveMaximum {layer['exclusiveMaximum']}")

    # —— 数组 ——
    if isinstance(instance, list):
        if "minItems" in layer and len(instance) < layer["minItems"]:
            errors.append(f"{path}: 元素数 {len(instance)} < minItems {layer['minItems']}")
        if "maxItems" in layer and len(instance) > layer["maxItems"]:
            errors.append(f"{path}: 元素数 {len(instance)} > maxItems {layer['maxItems']}")
        if "items" in layer:
            for i, item in enumerate(instance):
                errors.extend(validate(item, layer["items"], root, f"{path}[{i}]"))

    # —— 对象 ——
    if isinstance(instance, dict):
        props = layer.get("properties", {})
        pattern_props = layer.get("patternProperties", {})
        for key in layer.get("required", []):
            if key not in instance:
                errors.append(f"{path}: 缺少必填字段 {key!r}")
        if layer.get("additionalProperties") is False:
            allowed = set(props.keys())
            for key in instance:
                if key in allowed:
                    continue
                # JSON Schema 语义：additionalProperties 只约束「既不匹配 properties、
                # 也不匹配任何 patternProperties」的字段
                if any(re.search(p, key) for p in pattern_props):
                    continue
                errors.append(f"{path}: 不允许的字段 {key!r}")
        for key, sub in props.items():
            if key in instance:
                errors.extend(validate(instance[key], sub, root, f"{path}.{key}"))
        # patternProperties：按字段名形态约束取值（如 *_mm 尺寸字段必须是非负数值）
        for pattern, sub in pattern_props.items():
            for key, value in instance.items():
                if re.search(pattern, key):
                    errors.extend(validate(value, sub, root, f"{path}.{key}"))

    # —— 组合关键字 ——
    if "allOf" in layer:
        for i, sub in enumerate(layer["allOf"]):
            errors.extend(validate(instance, sub, root, f"{path}(allOf[{i}])"))
    if "anyOf" in layer:
        branch_errors = [validate(instance, sub, root, path) for sub in layer["anyOf"]]
        if all(branch_errors):
            errors.append(f"{path}: anyOf 全部失败：{branch_errors}")
    if "not" in layer:
        # 子 schema 通过 ⇒ 本层失败（取反语义）
        if not validate(instance, layer["not"], root, path):
            errors.append(f"{path}: 不应满足 not 子 schema")
    if "propertyNames" in layer and isinstance(instance, dict):
        # 每个属性名作为字符串实例，对该子 schema 校验；任一属性名不满足即失败
        for key in instance:
            errors.extend(
                validate(key, layer["propertyNames"], root, f"{path}.propertyNames[{key!r}]")
            )
    if "if" in layer:
        cond = validate(instance, layer["if"], root, path)
        if not cond:
            if "then" in layer:
                errors.extend(validate(instance, layer["then"], root, path))
        elif "else" in layer:
            errors.extend(validate(instance, layer["else"], root, path))

    return errors


def validate(instance: Any, schema: dict, root: dict | None = None, path: str = "$") -> list[str]:
    """按 schema 校验 instance，返回错误信息列表。

    `$ref` 展开为多个 layer：每层 $ref 的同级约束各成一个 layer，最终解析到的
    目标成为最后一个 layer（目标自身若还有 $ref 会继续展开）。对每个 layer
    分别执行完整校验主体并汇总错误，实现「合取」—— 同级不得覆盖或放宽目标约束。
    每层都跑 schema_keyword_errors；只有 layer 本身就是 root 对象时才算 root，
    避免目标层误报「definitions 仅允许在 root」。seen_refs 兜底阻止循环引用。
    """
    if root is None:
        root = schema
    if not isinstance(schema, dict):
        return [f"{path}: schema 必须是对象，实际 {type(schema).__name__}"]

    # —— 把 $ref 链展开为 layer 列表（不合并、不覆盖）——
    layers: list[dict] = []
    current = schema
    seen_refs: set[str] = set()
    while "$ref" in current:
        ref = current["$ref"]
        if not isinstance(ref, str):
            return [f"{path}: $ref 必须是字符串，实际 {ref!r}"]
        if ref in seen_refs:
            return [f"{path}: $ref 循环引用：{ref}"]
        seen_refs.add(ref)
        try:
            target = _resolve_ref(ref, root)
        except ValueError as exc:
            return [f"{path}: {exc}"]
        if not isinstance(target, dict):
            return [f"{path}: $ref 目标不是 schema 对象：{ref}"]
        sibling_layer = {k: v for k, v in current.items() if k != "$ref"}
        if sibling_layer:
            layers.append(sibling_layer)
        current = target  # 目标自身若还有 $ref，下一轮继续展开

    layers.append(current)  # 最终解析到的目标层

    errors: list[str] = []
    for layer in layers:
        errors.extend(_validate_layer(instance, layer, root, path, layer is root))
    return errors
