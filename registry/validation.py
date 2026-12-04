"""Registry 数据加载与一致性校验（单一真源逻辑）。

gen_registry.py（门禁）与 tests/test_registry.py 共用本模块，避免两处各写一份校验。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .schema_validator import scan_schema_keywords, validate as validate_schema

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

# A 级型号类实体的身份字段（B / C 级不得携带，A 级必须齐全）。
IDENTITY_FIELDS = ("vendor", "model_name", "revision", "datasheet_ref")

# A 级最小测量集：radiometry 下这三种绝对量，A 级**至少要被实测一项**（非 null 数值）。
ABSOLUTE_MEASURE_FIELDS = ("flux_lm", "radiance", "illuminance_lux")

# evidence.refs 单条引用的可验证形态（P2 硬化，S1 范围）：
#   - 官方资料 URL：http(s):// 开头且不含空白；
#   - 资料编号：ASCII 字母开头，只含字母/数字/._:#/-（如 DS-001、SRC-OPT-01、OPT-COH30#p12）。
# 中文自由描述不接受——它既不可机读也不可定位，应改写为 URL 或资料编号。
# 本常量与 `light_model.schema.json` 的 `evidence.refs.items.pattern` **必须同源**。
#
# 末尾使用 `(?![\s\S])` 而不是 `$`：Python 与 ECMAScript 的 `$` 都允许
# "字符串末尾换行之前"匹配，会让 "DS-001\n" 绕过；`(?![\s\S])` 在两种引擎中
# 都表示"后面不允许再有任何字符"，即严格的整串结束。
REF_PATTERN = r"^(https?://\S+|[A-Za-z][A-Za-z0-9._:#/-]*)(?![\s\S])"
_REF_RE = re.compile(REF_PATTERN)

# 单条引用最大长度（与 Schema 的 `maxLength` 同源）。
MAX_REF_LENGTH = 512

# A 级证据按实体类型定义（v0.7.0 S1 最终收尾）。
# 不再用 model_like 布尔把 LightModel 口径机械外推到其它实体：每个实体有自己的
# 适用范围、专属证据清单与 S1 开放状态。S1 未开放的实体只在表中登记口径，
# 代码不检查其 schema 中不存在的字段，避免代码与 Schema 互相矛盾。
#   applicable      : A 级概念是否适用于该实体
#   required_evidence: 该实体专属（两两不同）的 A 级证据清单
#   scope           : 适用范围说明
#   s1_status       : S1 阶段开放状态
#   enforced_in_s1  : 代码在 S1 是否真的执行该实体的证据检查
A_LEVEL_EVIDENCE_RULES: dict[str, dict] = {
    "light_types": {
        "applicable": False,
        "required_evidence": (),
        "scope": "分类学实体：schema 的 reality_level 是 const:'C'，A 级概念不适用，不得要求任何型号级字段",
        "s1_status": "A 级不适用（分类学实体恒为 C）",
        "enforced_in_s1": False,
    },
    "light_models": {
        "applicable": True,
        "required_evidence": (
            "vendor",
            "model_name",
            "revision",
            "datasheet_ref",
            "geometry.unit_kind=measured_mm（A 级禁止 illustrative 示意几何）",
            "radiometry 最小测量集（flux_lm / radiance / illuminance_lux 至少一项被实测）",
            "radiometry.calibration.instrument",
            "radiometry.calibration.cal_date",
            "radiometry.calibration.units（被测量量的单位声明）",
            "radiometry.uncertainty.kind",
            "radiometry.uncertainty.value",
            "radiometry.uncertainty.coverage",
            "evidence.refs",
        ),
        "scope": (
            "型号级证据：厂商身份 4 项 + 真实实测几何（measured_mm）+ 最小测量集"
            "（数值 / 单位 / 校准溯源 / 不确定度）+ 证据引用"
        ),
        "s1_status": "S1 已实现（保持现有检查强度）",
        "enforced_in_s1": True,
    },
    "lab_instances": {
        "applicable": True,
        "required_evidence": (
            "mount_point.unit_kind=measured_mm（安装实测几何）",
            "安装实测溯源",
        ),
        "scope": "实例级证据：安装实测几何与实测溯源（非型号级字段）",
        "s1_status": (
            "S1 未开放 A 级（mount_point schema 仅允许 const:'illustrative'；"
            "不得要求 evidence / survey_ref 等 schema 中不存在的字段）"
        ),
        "enforced_in_s1": False,
    },
    "spectral_curves": {
        "applicable": True,
        "required_evidence": (
            "source.ref",
            "source.instrument",
            "source.cal_date",
            "uncertainty.value（绝对值）",
            "values.unit（绝对单位）",
            "conditions（测量条件）",
        ),
        "scope": "曲线级证据：测量来源 + 绝对不确定度 + 绝对单位 + 测量条件",
        "s1_status": "S1 未开放（spectral_curves 为空集且 validate_spectral_stack 未实现）",
        "enforced_in_s1": False,
    },
}

# 光谱校验边界（v0.7.0 S1）：本阶段只校验 schema 定义，不实现光谱栈计算。
# 供门禁（scripts/gen_registry.py）与 tests/test_registry.py 共同引用，避免各处口径不一。
SPECTRAL_VALIDATION_SCOPE: dict[str, Any] = {
    "stage": SCHEMA_VERSION,
    "scope": "本阶段仅校验 spectral_curve.schema.json 定义与实例必填结构；空集合视为通过",
    "implemented": (
        "schema 定义（字段 / 类型 / 枚举 / 必填）",
        "实例必填结构（kind / wavelength / source / uncertainty 等）",
    ),
    "not_implemented": (
        "波段交集（wavelength range 交集）",
        "禁外推（不得在测量波段外 extrapolate）",
        "A 级绝对量分级（relative/absolute 单位与标定一致性）",
        "T(λ)/QE(λ) 乘算（滤光片透过率 × 传感器量子效率）",
    ),
    "claim_guard": "不得据此宣称 Q4 已具备",
}


def spectral_scope_statement(curve_count: int) -> str:
    """生成门禁输出用的光谱校验边界声明（供门禁与测试引用）。

    Args:
        curve_count: 当前 spectral_curves 实例数（本阶段为 0）。

    Returns:
        单行边界声明，明确列出未实现清单与「不得宣称 Q4 已具备」。
    """
    scope = SPECTRAL_VALIDATION_SCOPE
    items = "、".join(scope["not_implemented"])
    return (
        f"[gen_registry] 光谱曲线 {curve_count} 条：{scope['scope']}；"
        f"validate_spectral_stack（{items}）未实现，属后续能力；{scope['claim_guard']}"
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
    """逐实体按 JSON Schema 校验；并自检 schema 定义本身的关键字合法性。

    第二项是 v0.7.0 S1 收尾新增：schema 里写 `minmum` / `requried` 之类的
    拼写错误不再被静默忽略，门禁会直接报出未知关键字。
    """
    errors: list[str] = []
    for key, schema in schemas.items():
        errors.extend(f"{key} schema 定义 {e}" for e in scan_schema_keywords(schema))
    for key in ("light_types", "light_models", "lab_instances", "spectral_curves"):
        for i, item in enumerate(data[key]):
            errors.extend(
                f"{key}[{i}] {e}"
                for e in validate_schema(item, schemas[key], schemas[key])
            )
    return errors


# —— A/B/C 真实性统一规则（v0.7.0 S1 收尾）——
# 四实体共用同一套 A/B/C 判定函数。LightType 恒 C 由 schema const:"C" 保证；
# SpectralCurve 的等级位于 source.reality_level。A 级证据按实体类型查表分派。
def _reality_label(group: str, id_key: str, entity: dict) -> str:
    """构造带实体标识的错误前缀。"""
    return f"{group}[{entity.get(id_key, '?')}]"


def _reality_c(entity: dict, label: str) -> list[str]:
    """C（结构示意）：绝对量字段与型号身份字段全部为 null。

    非型号类实体（LightType / LabInstance / SpectralCurve）本就没有这些路径，
    get_path 返回 None 即视为 null，天然通过，不会对实例校验误报。
    """
    errors: list[str] = []
    for dotted in ABSOLUTE_NULL_PATHS:
        if get_path(entity, dotted) is not None:
            errors.append(f"{label} C 级字段 {dotted} 必须为 null")
    for field in IDENTITY_FIELDS:
        if get_path(entity, field) is not None:
            errors.append(f"{label} C 级型号身份字段 {field} 必须为 null")
    return errors


# B 级专属规则（按实体类型定义）。
# 关键口径：SpectralCurve 的 B 级**只允许相对量表达**——绝对光谱辐照度 / 绝对光谱辐亮度 /
# 绝对不确定度必须 A 级并带标定溯源，B 级不得用它们冒充。
B_LEVEL_RULES: dict[str, dict] = {
    "light_types": {
        "applicable": False,
        "scope": "分类学实体恒为 C，B 级不适用",
        "s1_status": "不适用",
    },
    "light_models": {
        "applicable": True,
        "forbidden_absolute_paths": ABSOLUTE_NULL_PATHS,
        "scope": "型号级：近似方法 + 失效边界齐备；绝对光学量与厂商身份字段一律不得携带",
        "s1_status": "S1 已实现",
    },
    "lab_instances": {
        "applicable": True,
        "forbidden_absolute_paths": ABSOLUTE_NULL_PATHS,
        "scope": "实例级：近似方法 + 失效边界齐备；绝对光学量与厂商身份字段一律不得携带",
        "s1_status": "S1 已实现",
    },
    "spectral_curves": {
        "applicable": True,
        # B 级允许的三类曲线：相对 SPD / 滤光片透过率 / 传感器 QE
        "allowed_kinds": ("relative_spd", "filter_transmittance", "sensor_qe"),
        # B 级只用相对量单位（白名单）：绝对光谱辐照度 / 绝对光谱辐亮度单位一律拒绝
        "allowed_units": ("relative",),
        # B 级只用相对不确定度（白名单）：绝对不确定度不得冒充 A 级标定
        "allowed_uncertainty_kinds": ("relative",),
        "required_fields": ("kind", "values.unit", "uncertainty.kind"),
        "scope": (
            "曲线级：B 级只允许相对量表达。values.unit 只能是 relative；"
            "绝对光谱辐照度 / 绝对光谱辐亮度（及其单位）、绝对不确定度必须 A 级"
            "并带标定溯源（source.ref + instrument + cal_date）"
        ),
        "s1_status": "S1 已实现准入规则（数据集仍为空集，不填入任何曲线）",
    },
}


def _spectral_curve_b_errors(entity: dict, label: str, rule: dict) -> list[str]:
    """SpectralCurve 的 B 级专属规则：只允许相对量。

    与 `spectral_curve.schema.json` 的 B 级 `allOf.if/then` 同口径（白名单）：
      kind          ∈ {relative_spd, filter_transmittance, sensor_qe}
      values.unit   == "relative"（绝对光谱辐照度 / 绝对光谱辐亮度单位一律拒绝）
      uncertainty.kind == "relative"（绝对不确定度冒充 A 级标定，一律拒绝）

    Schema 用 enum/const 收紧，这里用允许集合再拦一次，两层结论一致。
    """
    if not rule.get("allowed_kinds"):
        return []
    errors: list[str] = []
    kind = get_path(entity, "kind")
    unit = get_path(entity, "values.unit")
    unc_kind = get_path(entity, "uncertainty.kind")
    # 必填：缺失时 Schema 层会报「缺少必填字段」，这里也报，避免只跑一致性层时漏过
    for name, value in (("kind", kind), ("values.unit", unit), ("uncertainty.kind", unc_kind)):
        if value is None:
            errors.append(f"{label} B 级需 {name}")
    if kind is not None and kind not in rule["allowed_kinds"]:
        errors.append(
            f"{label} B 级 kind {kind} 不在允许集合 {list(rule['allowed_kinds'])} 内"
            "（绝对光谱辐照度 / 绝对光谱辐亮度必须 A 级）"
        )
    if unit is not None and unit not in rule["allowed_units"]:
        errors.append(
            f"{label} B 级 values.unit {unit} 不在允许集合 {list(rule['allowed_units'])} 内"
            "（B 级只能用相对量单位 relative）"
        )
    if unc_kind is not None and unc_kind not in rule["allowed_uncertainty_kinds"]:
        errors.append(
            f"{label} B 级 uncertainty.kind {unc_kind} 不在允许集合 "
            f"{list(rule['allowed_uncertainty_kinds'])} 内"
            "（绝对不确定度冒充 A 级标定）"
        )
    return errors


def _reality_b(entity: dict, label: str, group: str) -> list[str]:
    """B（工程近似）：按实体类型分派专属规则。

    通用：approximation.method + approximation.failure_boundary 齐备。
    型号级 / 实例级：不得携带 A 级绝对量字段与型号身份字段。
    曲线级（SpectralCurve）：kind / values.unit / uncertainty.kind 必填，
    且不得为绝对光谱 kind、绝对光谱单位或绝对不确定度。
    """
    errors: list[str] = []
    approximation = get_path(entity, "approximation") or {}
    if not isinstance(approximation, dict) or not approximation.get("method"):
        errors.append(f"{label} B 级需 approximation.method")
    if not isinstance(approximation, dict) or not approximation.get("failure_boundary"):
        errors.append(f"{label} B 级需 approximation.failure_boundary")
    rule = B_LEVEL_RULES.get(group, {})
    for dotted in rule.get("forbidden_absolute_paths", ()):
        if get_path(entity, dotted) is not None:
            errors.append(f"{label} B 级不得携带 A 级绝对量字段 {dotted}")
    for field in IDENTITY_FIELDS:
        if get_path(entity, field) is not None:
            errors.append(f"{label} B 级不得携带型号身份字段 {field}")
    errors.extend(_spectral_curve_b_errors(entity, label, rule))
    return errors


def _check_model_level_evidence(entity: dict, label: str) -> list[str]:
    """LightModel 专属型号级证据检查（A 级 = 真实可标定）。

    **S1 的 A 级最小测量集**（本函数与 `light_model.schema.json` 的 A 级 `allOf` 同口径）：
      1. 身份：vendor / model_name / revision / datasheet_ref；
      2. 几何：**必须是真实实测**——`geometry.unit_kind == "measured_mm"`，
         **禁止 `illustrative`**（示意相对比例不得冒充真实机械尺寸）；
      3. 绝对量：`radiometry` 的 flux_lm / radiance / illuminance_lux
         **至少要被实测一项**（非 null 数值），未测项允许为 null；
      4. 校准溯源：`radiometry.calibration` 须带 instrument + cal_date + units，
         且 units 必须声明**被测量的那个量**的单位；
      5. 不确定度：`radiometry.uncertainty` 须带 kind + value + coverage；
      6. 证据：`evidence.refs` 非空。
    该函数只由 light_models 分派，绝不外推到其它实体。
    """
    errors: list[str] = []
    for field in IDENTITY_FIELDS:
        if not entity.get(field):
            errors.append(f"{label} A 级缺 {field}")

    # —— 几何必须是真实实测（A 级禁止 illustrative，且至少一个实测尺寸）——
    geometry = entity.get("geometry")
    if not isinstance(geometry, dict):
        errors.append(f"{label} A 级 geometry 必须是对象（真实实测几何）")
    elif geometry.get("unit_kind") != "measured_mm":
        errors.append(
            f"{label} A 级 geometry.unit_kind 必须为 measured_mm"
            f"（实际 {geometry.get('unit_kind')!r}；A 级禁止 illustrative 示意几何）"
        )
    else:
        # 至少一个合法的实测尺寸字段（*_mm / *_mm2，值为非负数值）。
        # unit_kind / note / 计数字段（*count）都不算实测尺寸。
        measured_dims = [
            k for k, v in geometry.items()
            if _MM_SUFFIX.search(k)
            and isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0
        ]
        if not measured_dims:
            errors.append(
                f"{label} A 级 geometry 至少要有一个实测尺寸字段（*_mm / *_mm2）；"
                "unit_kind / note / 计数字段（*count）不算实测尺寸"
            )

    # —— 最小测量集：至少一项绝对量被实测 ——
    measured: list[str] = []
    for field in ABSOLUTE_MEASURE_FIELDS:
        value = get_path(entity, f"radiometry.{field}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            measured.append(field)
    if not measured:
        errors.append(
            f"{label} A 级最小测量集缺失：radiometry 的 "
            f"{' / '.join(ABSOLUTE_MEASURE_FIELDS)} 至少要有一项被实测（非 null 数值）"
        )

    # —— 校准溯源与单位声明 ——
    calibration = get_path(entity, "radiometry.calibration")
    if not isinstance(calibration, dict):
        errors.append(f"{label} A 级绝对量缺 radiometry.calibration（标定溯源）")
    else:
        # 溯源仪器 / 日期：不确定度来源
        for key in ("instrument", "cal_date"):
            if not calibration.get(key):
                errors.append(
                    f"{label} A 级 radiometry.calibration 缺 {key}（单位与不确定度溯源）"
                )
        units = calibration.get("units")
        if not isinstance(units, dict) or not units:
            errors.append(
                f"{label} A 级 radiometry.calibration 缺 units（被测量量的单位声明）"
            )
        else:
            for field in measured:
                if not units.get(field):
                    errors.append(
                        f"{label} A 级 radiometry.calibration.units 缺 {field} 的单位"
                    )

    # —— 不确定度（A 级：value / coverage 必须是非负数值，不允许 null）——
    uncertainty = get_path(entity, "radiometry.uncertainty")
    if not isinstance(uncertainty, dict):
        errors.append(f"{label} A 级绝对量缺 radiometry.uncertainty（不确定度声明）")
    else:
        if not uncertainty.get("kind"):
            errors.append(f"{label} A 级 radiometry.uncertainty 缺 kind")
        for key in ("value", "coverage"):
            value = uncertainty.get(key)
            if value is None:
                errors.append(f"{label} A 级 radiometry.uncertainty 缺 {key}（不允许 null）")
            elif isinstance(value, bool) or not isinstance(value, (int, float)):
                errors.append(
                    f"{label} A 级 radiometry.uncertainty {key} 必须是数值，实际 {value!r}"
                )
            elif value < 0:
                errors.append(f"{label} A 级 radiometry.uncertainty {key} 不得为负：{value}")

    refs = get_path(entity, "evidence.refs")
    if not refs:
        errors.append(f"{label} A 级 evidence.refs 必须非空")
    else:
        # 每条引用必须可验证：非空、非纯空白、长度受限、且匹配 REF_PATTERN。
        # 匹配用**原值**（不 strip）：否则 " DS-001" 会业务层放行、Schema 拒绝，两层口径分裂。
        for i, ref in enumerate(refs):
            if not isinstance(ref, str) or not ref.strip():
                errors.append(f"{label} A 级 evidence.refs[{i}] 不能为空字符串或纯空白")
            elif len(ref) > MAX_REF_LENGTH:
                errors.append(
                    f"{label} A 级 evidence.refs[{i}] 超过 {MAX_REF_LENGTH} 字符"
                    f"（实际 {len(ref)}）"
                )
            elif not _REF_RE.match(ref):
                errors.append(
                    f"{label} A 级 evidence.refs[{i}] 不是可验证的 URL 或资料编号：{ref!r}"
                    "（中文自由描述请改写为官方 URL 或资料编号）"
                )
    return errors


def _reality_a(entity: dict, label: str, group: str) -> list[str]:
    """A（真实可标定）：按 A_LEVEL_EVIDENCE_RULES[group] 查表分派。

    S1 仅对 light_models 执行型号级完整证据检查；light_types 的 A 级概念不适用；
    lab_instances / spectral_curves 在 S1 未开放 A 级，仅在规则表中登记专属证据口径，
    代码不要求其 schema 中不存在的字段，避免代码与 Schema 互相矛盾。
    四实体共用「A 级不得携带 approximation（未说明的估计值）」通用规则。
    """
    rule = A_LEVEL_EVIDENCE_RULES.get(group)
    if rule is None:
        return [f"{label} 缺少 A 级证据规则定义（group={group!r}）"]
    errors: list[str] = []
    if rule["applicable"] and rule["enforced_in_s1"]:
        errors.extend(_check_model_level_evidence(entity, label))
    # 通用：A 级不得有未说明的估计值（工程近似由 B 级承载）。
    approximation = get_path(entity, "approximation")
    if approximation not in (None, {}):
        errors.append(f"{label} A 级不得携带未说明的估计值（approximation 应为空）")
    return errors


def validate_reality_levels(data: dict) -> list[str]:
    """四实体统一 A/B/C 真实性规则，返回错误列表。

    规则：
      A 真实可标定 —— 按 A_LEVEL_EVIDENCE_RULES 按实体类型分派专属证据，
                      不得有未说明的估计值（不得携带 approximation）；
      B 工程近似   —— approximation.method + failure_boundary，且不得携带 A 级绝对量；
                      按 B_LEVEL_RULES 分派实体专属规则（SpectralCurve 的 B 级
                      只允许相对量：禁绝对光谱 kind / 绝对光谱单位 / 绝对不确定度）；
      C 结构示意   —— ABSOLUTE_NULL_PATHS 全 null，型号身份字段全 null；
      未知等级     —— 报错。
    """
    groups = (
        ("light_types", "type_id", "reality_level"),
        ("light_models", "model_id", "reality_level"),
        ("lab_instances", "instance_id", "reality_level"),
        ("spectral_curves", "curve_id", "source.reality_level"),
    )
    errors: list[str] = []
    for group, id_key, level_path in groups:
        for entity in data.get(group, []):
            label = _reality_label(group, id_key, entity)
            level = get_path(entity, level_path)
            if level not in ("A", "B", "C"):
                errors.append(f"{label} 未知 reality_level：{level!r}（仅接受 A/B/C）")
            elif level == "C":
                errors.extend(_reality_c(entity, label))
            elif level == "B":
                errors.extend(_reality_b(entity, label, group))
            else:
                errors.extend(_reality_a(entity, label, group))
    return errors


def validate_consistency(data: dict) -> list[str]:
    """跨实体一致性 + 真实性 + 单位语义 + 默认值范围。"""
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

    # 4)+5) 四实体统一 A/B/C 真实性规则（A 级按实体类型查表分派）
    errors.extend(validate_reality_levels(data))

    # 6) 几何单位语义
    for obj in _iter_unit_kind_objects(data):
        kind = obj.get("unit_kind")
        if kind == "illustrative":
            for k in obj:
                if _MM_SUFFIX.search(k):
                    errors.append(f"illustrative 几何字段名不得带 _mm：{k!r}（{obj.get('note', '')}）")
        elif kind == "measured_mm":
            for k, v in obj.items():
                if k.endswith("_count") or k in ("count", "led_count"):
                    continue  # 计数不是尺寸
                if _MM_SUFFIX.search(k):
                    # 实测尺寸字段：必须是非负数值（与 Schema 层 patternProperties 同口径）
                    if isinstance(v, bool) or not isinstance(v, (int, float)):
                        errors.append(f"measured_mm 尺寸字段 {k!r} 必须是数值，实际 {v!r}")
                    elif v < 0:
                        errors.append(f"measured_mm 尺寸字段 {k!r} 不得为负：{v}")
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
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
