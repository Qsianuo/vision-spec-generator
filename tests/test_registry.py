"""v0.7.0 S1 Light Registry 回归测试。

覆盖 9 条校验规则 + 生成同步 + 迁移口径 + S1 收尾修订 + S1 最终收尾
（$ref 合取 / B 级 Schema 落地 / A 级证据按实体分派 / 迁移零漂移口径）。
只读测试：不修改仓库任何文件（A/B 级与光谱假数据均为内存构造）。
"""
from __future__ import annotations

import copy
import dataclasses
import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import registry  # noqa: E402
from registry import (  # noqa: E402
    UnknownTypeError, get_registry,
)
from registry.schema_validator import (  # noqa: E402
    scan_schema_keywords, validate as validate_schema,
)
from registry.validation import (  # noqa: E402
    ABSOLUTE_NULL_PATHS, A_LEVEL_EVIDENCE_RULES, IDENTITY_FIELDS,
    SPECTRAL_VALIDATION_SCOPE, get_path, load_data, load_schemas,
    spectral_scope_statement, validate_all, validate_consistency,
    validate_reality_levels, validate_schema_layer,
)

DATA_DIR = ROOT / "registry" / "data"
SCHEMA_DIR = ROOT / "registry" / "schema"
GEN_PATH = ROOT / "registry" / "_generated.py"

TYPES = ["RS", "2BS", "HFS", "PHFS", "CO", "DS", "LPG", "TUG"]


def _b_spectral_curve(kind="relative_spd", unit="relative", uncertainty_kind="relative",
                      curve_id="FAKE-B-REL", with_approximation=True, level="B"):
    """构造一条**内存中的** B 级光谱曲线（只用于测试，绝不写入真源数据）。

    默认是一张「合法 B 级相对 SPD」：kind=relative_spd / values.unit=relative /
    uncertainty.kind=relative，且带齐 approximation.method + failure_boundary。
    `level` 可切到 "A" / "C" 以构造对应等级样本。
    """
    curve = {
        "curve_id": curve_id,
        "kind": kind,
        "wavelength": {"unit": "nm", "range": [400, 700], "step_nm": 1.0, "samples_nm": None},
        "values": {"unit": unit, "samples": [0.1, 0.5, 1.0]},
        "source": {"reality_level": level, "ref": None, "instrument": None, "cal_date": None},
        "conditions": {
            "geometry": {
                "distance_mm": None, "angle_deg": None,
                "area_mm2": None, "solid_angle_sr": None,
            },
            "temperature_K": 3000.0,
            "wavelength_resolution_nm": 1.0,
        },
        "uncertainty": {"kind": uncertainty_kind, "value": 0.05, "coverage": 2.0},
    }
    if with_approximation:
        curve["approximation"] = {"method": "相对 SPD 缩放", "failure_boundary": "禁外推"}
    return curve


def _to_a_level(model, **overrides):
    """把真源 C 级 model 复制成**完整合法**的 A 级 model（内存夹具，绝不写入真源）。

    满足 S1 的 A 级最小测量集：身份 4 项 + 真实实测几何（measured_mm）+
    至少一项绝对量被实测 + 校准溯源（instrument / cal_date / units）+
    不确定度（kind / value / coverage）+ evidence.refs。
    """
    m = copy.deepcopy(model)
    m.update({
        "model_id": "OPT-TEST-7045",
        "reality_level": "A",
        "vendor": "OPT",
        "model_name": "RS-7045",
        "revision": "A",
        "datasheet_ref": "DS-001",
        "geometry": {"unit_kind": "measured_mm", "radius_mm": 38.0},
        "radiometry": {
            "flux_lm": 1200.0,
            "radiance": None,
            "illuminance_lux": None,
            "calibration": {
                "instrument": "X",
                "cal_date": "2026-01-01",
                "units": {"flux_lm": "lm"},
            },
            "uncertainty": {"kind": "relative", "value": 0.05, "coverage": 2.0},
        },
        "evidence": {"refs": ["DS-001"]},
    })
    m.update(overrides)
    return m


def _load_gen_module():
    spec = importlib.util.spec_from_file_location("gen_registry_script", ROOT / "scripts" / "gen_registry.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class RegistryTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_data(DATA_DIR)
        cls.schemas = load_schemas(SCHEMA_DIR)
        cls.reg = get_registry()

    def _mutated(self):
        return copy.deepcopy(self.data)


class TestSchemaAndConsistency(RegistryTestBase):
    def test_validate_all_passes_on_repo_data(self):
        errors = validate_all(self.data, self.schemas)
        self.assertEqual(errors, [], f"Registry 校验未通过：{errors}")

    def test_rule1_primary_key_uniqueness(self):
        for key, items in (("type_id", self.data["light_types"]),
                           ("model_id", self.data["light_models"]),
                           ("instance_id", self.data["lab_instances"])):
            ids = [it[key] for it in items]
            self.assertEqual(len(ids), len(set(ids)), f"{key} 存在重复")
        # loader 索引数量与数据条数一致
        self.assertEqual(len(self.reg.types), len(self.data["light_types"]))
        self.assertEqual(len(self.reg.models), len(self.data["light_models"]))
        self.assertEqual(len(self.reg.instances), len(self.data["lab_instances"]))

    def test_rule2_model_type_fk(self):
        type_ids = {t["type_id"] for t in self.data["light_types"]}
        for m in self.data["light_models"]:
            self.assertIn(m["type_id"], type_ids, f"{m['model_id']} 的 type_id 外键缺失")

    def test_rule3_instance_model_fk(self):
        model_ids = {m["model_id"] for m in self.data["light_models"]}
        for inst in self.data["lab_instances"]:
            self.assertIn(inst["model_id"], model_ids, f"{inst['instance_id']} 的 model_id 外键缺失")

    def test_rule4_reality_level_rules_a_requires_source_and_units(self):
        # 构造一个完整 A 级模型（替换 RS），校验应通过
        data = self._mutated()
        a_model = _to_a_level(data["light_models"][0])
        data["light_models"][0] = a_model
        # 同步把 RS 安装实例指向新 model，保持外键一致
        for inst in data["lab_instances"]:
            if inst["model_id"] == "UNVERIFIED::RS":
                inst["model_id"] = "OPT-TEST-7045"
        self.assertEqual(validate_schema_layer(data, self.schemas), [])
        self.assertEqual(validate_consistency(data), [])
        # 抽掉来源 → 必须报错
        broken = copy.deepcopy(data)
        broken["light_models"][0]["datasheet_ref"] = None
        errs = validate_schema_layer(broken, self.schemas) + validate_consistency(broken)
        self.assertTrue(any("datasheet_ref" in e for e in errs), errs)
        # A 级 measured_mm 写了无单位的数值字段 → 必须报错
        broken2 = copy.deepcopy(data)
        broken2["light_models"][0]["geometry"] = {"unit_kind": "measured_mm", "radius": 38.0}
        errs2 = validate_consistency(broken2)
        self.assertTrue(any("measured_mm" in e for e in errs2), errs2)

    def test_rule5_c_level_absolute_fields_null_per_field(self):
        for m in self.data["light_models"]:
            self.assertEqual(m["reality_level"], "C", f"{m['model_id']} 应为 C 级占位")
            for path in ABSOLUTE_NULL_PATHS:
                self.assertIsNone(get_path(m, path), f"{m['model_id']} 的 {path} 必须为 null")
        # loader 端同样逐字段 null
        for model in self.reg.models.values():
            self.assertIsNone(model.geometry)
            self.assertIsNone(model.radiometry["flux_lm"])
            self.assertIsNone(model.radiometry["radiance"])
            self.assertIsNone(model.radiometry["illuminance_lux"])
            self.assertIsNone(model.radiometry["calibration"])
            self.assertIsNone(model.optical["photometry"]["table"])
            self.assertIsNone(model.optical["polarization"]["extinction_ratio"])

    def test_rule5b_c_level_nonnull_absolute_is_rejected(self):
        data = self._mutated()
        data["light_models"][0]["radiometry"]["flux_lm"] = 999.0
        errs = validate_schema_layer(data, self.schemas) + validate_consistency(data)
        self.assertTrue(any("flux_lm" in e for e in errs), errs)

    def test_rule6_geometry_unit_semantics(self):
        # 现有 illustrative 几何字段名不得带 _mm
        for t in self.data["light_types"]:
            for k in t["geometry_template"]:
                self.assertNotRegex(k, r"_mm2?$", f"{t['type_id']} 的 illustrative 字段 {k} 不得带 _mm")
        # loader 的 mount_point 同为 illustrative
        for inst in self.reg.instances.values():
            self.assertEqual(inst.mount_point["unit_kind"], "illustrative")
            for k in inst.mount_point:
                self.assertNotRegex(k, r"_mm2?$")
        # 反向：illustrative 用了 _mm → 报错
        bad = {"light_types": [{"type_id": "RS",
                                "geometry_template": {"unit_kind": "illustrative", "radius_mm": 1.0}}],
               "light_models": [], "lab_instances": [], "spectral_curves": []}
        self.assertTrue(any("illustrative" in e for e in validate_consistency(bad)))

    def test_rule7_defaults_within_allowed_ranges(self):
        for inst in self.reg.instances.values():
            h_lo, h_hi = inst.allowed_h_range_mm
            self.assertLessEqual(h_lo, h_hi)
            self.assertTrue(h_lo <= inst.default_h_mm <= h_hi)
            t_lo, t_hi = inst.allowed_tilt_range_deg
            self.assertTrue(t_lo <= inst.default_tilt_deg <= t_hi)
            a_lo, a_hi = inst.allowed_azimuth_range_deg
            self.assertTrue(a_lo <= inst.default_azimuth_deg <= a_hi)
        # 反向：越界默认值被拒
        data = self._mutated()
        data["lab_instances"][0]["default_h_mm"] = 999
        self.assertTrue(any("超出" in e for e in validate_consistency(data)))


class TestLoaderBehaviour(RegistryTestBase):
    def test_rule8_unknown_type_no_fallback(self):
        with self.assertRaises(UnknownTypeError):
            self.reg.get_type("NOT_A_TYPE")
        with self.assertRaises(KeyError):
            self.reg.get_model("UNVERIFIED::NOPE")
        with self.assertRaises(KeyError):
            self.reg.get_instance("LAB-01/NOPE")
        # 明确不是回退成 RS
        self.assertNotEqual(getattr(self.reg, "get_type", None), None)

    def test_rule9_readonly_after_load(self):
        with self.assertRaises(TypeError):
            self.reg.types["NEW"] = None  # MappingProxyType
        with self.assertRaises((dataclasses.FrozenInstanceError, AttributeError)):
            self.reg.get_type("RS").type_id = "X"
        with self.assertRaises(TypeError):
            self.reg.get_instance("LAB-01/RS").mount_point["x_u"] = 1.0
        with self.assertRaises((dataclasses.FrozenInstanceError, AttributeError)):
            self.reg.get_instance("LAB-01/RS").default_h_mm = 1

    def test_correspondence_8_8_8(self):
        self.assertEqual(len(self.reg.types), 8)
        self.assertEqual(len(self.reg.models), 8)
        self.assertEqual(len(self.reg.instances), 8)
        for t in TYPES:
            self.assertIn(t, self.reg.types)
            self.assertIn(f"UNVERIFIED::{t}", self.reg.models)
        # 每个 type 的 model.type_id 回指正确
        for model in self.reg.models.values():
            self.assertEqual(model.model_id, f"UNVERIFIED::{model.type_id}")
            self.assertIn(model.type_id, self.reg.types)


class TestGeneratorAndMigration(RegistryTestBase):
    def test_generated_module_in_sync(self):
        mod = _load_gen_module()
        expected = mod.render_module(self.data)
        self.assertEqual(GEN_PATH.read_text(encoding="utf-8"), expected,
                         "registry/_generated.py 与真源不同步，请运行 python scripts/gen_registry.py")

    def test_migration_no_mismatch_on_compared_fields(self):
        mod = _load_gen_module()
        mismatches = mod.check_migration(self.data)
        self.assertEqual(mismatches, [], f"有旧值来源字段出现不一致：{mismatches}")


# ── S1 收尾第 1 项 / 最终收尾任务 1：$ref 合取语义 ──────────────────
class TestSchemaValidator(unittest.TestCase):
    def test_ref_sibling_minimum_is_enforced(self):
        schema = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {"v": {"$ref": "#/definitions/num", "minimum": 10}},
            "definitions": {"num": {"type": "number"}},
        }
        errs = validate_schema({"v": 5}, schema, schema)
        self.assertTrue(any("minimum" in e for e in errs), errs)
        self.assertEqual(validate_schema({"v": 12}, schema, schema), [])

    def test_ref_target_constraints_still_applied(self):
        schema = {
            "type": "object",
            "properties": {"v": {"$ref": "#/definitions/num", "maximum": 100}},
            "definitions": {"num": {"type": "number"}},
        }
        self.assertTrue(any("期望类型" in e for e in validate_schema({"v": "oops"}, schema, schema)))
        self.assertTrue(any("maximum" in e for e in validate_schema({"v": 101}, schema, schema)))

    def test_ref_constraints_are_conjunctive_not_overriding(self):
        """目标 minimum=0 + 同级 minimum=10 必须合取，不能覆盖/放宽。"""
        schema = {
            "type": "object",
            "properties": {"v": {"$ref": "#/definitions/num", "minimum": 10}},
            "definitions": {"num": {"type": "number", "minimum": 0}},
        }
        # -1：目标与同级两条 minimum 错误都要出现
        errs_neg = validate_schema({"v": -1}, schema, schema)
        self.assertTrue(any("minimum 0" in e for e in errs_neg), errs_neg)
        self.assertTrue(any("minimum 10" in e for e in errs_neg), errs_neg)
        # 5：只有同级 minimum=10 报错
        errs_mid = validate_schema({"v": 5}, schema, schema)
        self.assertTrue(any("minimum 10" in e for e in errs_mid), errs_mid)
        self.assertFalse(any("minimum 0" in e for e in errs_mid), errs_mid)
        # 12：两层都通过
        self.assertEqual(validate_schema({"v": 12}, schema, schema), [])

    def test_ref_maxitems_conflict_both_directions(self):
        # ① 目标 maxItems=8 / 同级 maxItems=1：长度 5 报错，长度 0 通过
        tight = {
            "type": "object",
            "properties": {"a": {"$ref": "#/definitions/arr", "maxItems": 1}},
            "definitions": {"arr": {"type": "array", "maxItems": 8,
                                    "items": {"type": "number"}}},
        }
        errs = validate_schema({"a": [1, 2, 3, 4, 5]}, tight, tight)
        self.assertTrue(any("maxItems 1" in e for e in errs), errs)
        self.assertEqual(validate_schema({"a": []}, tight, tight), [])
        # ② 目标 maxItems=8 / 同级 maxItems=10：长度 9 仍报错（目标未被放宽），长度 8 通过
        loose = {
            "type": "object",
            "properties": {"a": {"$ref": "#/definitions/arr", "maxItems": 10}},
            "definitions": {"arr": {"type": "array", "maxItems": 8,
                                    "items": {"type": "number"}}},
        }
        errs9 = validate_schema({"a": [0] * 9}, loose, loose)
        self.assertTrue(any("maxItems 8" in e for e in errs9), errs9)
        self.assertEqual(validate_schema({"a": [0] * 8}, loose, loose), [])

    def test_ref_target_constraints_not_relaxed_by_sibling(self):
        """同名约束关键字参数化：目标约束在同级存在不同取值时仍生效。"""
        cases = (
            ({"minimum": 10}, {"minimum": 0}, 5, "minimum 10"),
            ({"maximum": 10}, {"maximum": 100}, 50, "maximum 10"),
            ({"minLength": 6}, {"minLength": 1}, "abc", "minLength 6"),
            ({"maxLength": 3}, {"maxLength": 20}, "abcdef", "maxLength 3"),
            ({"minItems": 4}, {"minItems": 1}, [1, 2], "minItems 4"),
            ({"maxItems": 2}, {"maxItems": 20}, [1, 2, 3], "maxItems 2"),
            ({"enum": ["x"]}, {"enum": ["x", "y"]}, "y", "枚举 ['x']"),
            ({"const": "A"}, {"const": "B"}, "B", "期望常量 'A'"),
            ({"pattern": "^a"}, {"pattern": "^."}, "bbb", "pattern '^a'"),
        )
        for target_kw, sibling_kw, value, needle in cases:
            with self.subTest(target=target_kw, sibling=sibling_kw):
                schema = {
                    "type": "object",
                    "properties": {"v": {"$ref": "#/definitions/base", **sibling_kw}},
                    "definitions": {"base": dict(target_kw)},
                }
                errs = validate_schema({"v": value}, schema, schema)
                self.assertTrue(
                    any(needle in e for e in errs),
                    f"目标约束 {target_kw} 被同级 {sibling_kw} 放宽：{errs}",
                )

    def test_ref_required_from_target_is_not_dropped(self):
        schema = {
            "type": "object",
            "properties": {"v": {"$ref": "#/definitions/base", "required": ["b"]}},
            "definitions": {
                "base": {"required": ["a"], "properties": {"a": {}, "b": {}}}
            },
        }
        errs = validate_schema({"v": {"b": 1}}, schema, schema)
        self.assertTrue(any("缺少必填字段 'a'" in e for e in errs), errs)
        self.assertEqual(validate_schema({"v": {"a": 1, "b": 1}}, schema, schema), [])

    def test_ref_cycle_is_reported_not_hung(self):
        schema = {
            "type": "object",
            "properties": {"v": {"$ref": "#/definitions/loop"}},
            "definitions": {"loop": {"$ref": "#/definitions/loop"}},
        }
        errs = validate_schema({"v": 1}, schema, schema)
        self.assertTrue(any("循环引用" in e for e in errs), errs)

    def test_unknown_schema_keyword_is_rejected(self):
        for bad in ("minmum", "requried", "propertes", "additonalProperties"):
            with self.subTest(keyword=bad):
                schema = {"type": "number", bad: 1}
                errs = validate_schema(1, schema, schema)
                self.assertTrue(any(f"未知 schema 关键字 '{bad}'" in e for e in errs), errs)

    def test_annotations_allowed_and_definitions_only_at_root(self):
        schema = {
            "$schema": "x", "$id": "y", "title": "t", "description": "d",
            "definitions": {"num": {"type": "number"}},
            "type": "object",
            "properties": {"v": {"$ref": "#/definitions/num"}},
        }
        self.assertEqual(validate_schema({"v": 1}, schema, schema), [])
        nested = {
            "type": "object",
            "properties": {
                "v": {"definitions": {"num": {"type": "number"}}, "type": "number"},
            },
        }
        errs = validate_schema({"v": 1}, nested, nested)
        self.assertTrue(any("仅允许在 root 定义" in e for e in errs), errs)

    def test_all_four_repo_schemas_pass_keyword_scan(self):
        schemas = load_schemas(SCHEMA_DIR)
        self.assertEqual(len(schemas), 4)
        for key, schema in schemas.items():
            with self.subTest(schema=key):
                self.assertEqual(scan_schema_keywords(schema), [], key)
        # 现有 4 份 schema + 真源数据全部仍通过完整校验
        self.assertEqual(validate_schema_layer(load_data(DATA_DIR), schemas), [])


# ── 最终收尾任务 2：B 级 Schema 真正落地 ──────────────────────────────
class TestBLevelSchema(RegistryTestBase):
    """必须用真实 load_schemas() 读出的 schema + 真实 validate_schema() 验证。"""

    def _b_model(self):
        model = copy.deepcopy(self.data["light_models"][0])
        model.update({
            "reality_level": "B",
            "approximation": {"method": "Lambertian 拟合", "failure_boundary": "仅 400-700nm 有效"},
        })
        return model

    def _b_instance(self):
        inst = copy.deepcopy(self.data["lab_instances"][0])
        inst.update({
            "reality_level": "B",
            "approximation": {"method": "结构估算", "failure_boundary": "h>120mm 失效"},
        })
        return inst

    def test_b_schema_approximation_defined_on_disk(self):
        schemas = load_schemas(SCHEMA_DIR)  # 真实读盘，不用内存 dict 冒充
        for key in ("light_models", "lab_instances", "spectral_curves"):
            with self.subTest(schema=key):
                self.assertIn("approximation", schemas[key]["properties"], key)
                self.assertIs(schemas[key]["additionalProperties"], False, key)
                self.assertEqual(len(schemas[key]["properties"]["approximation"]["anyOf"]), 2, key)
        for key in ("light_models", "lab_instances"):
            with self.subTest(allOf=key):
                b_branches = [
                    b for b in schemas[key]["allOf"]
                    if b.get("if", {}).get("properties", {}).get("reality_level", {}).get("const") == "B"
                ]
                self.assertEqual(len(b_branches), 1, key)
                self.assertIn("approximation", b_branches[0]["then"]["required"], key)

    def test_b_level_model_and_instance_pass_real_schema(self):
        data = self._mutated()
        data["light_models"][0] = self._b_model()
        data["lab_instances"][0] = self._b_instance()
        # 真实 Schema Validator 直接校验两个内存构造的 B 级实体
        model_errors = validate_schema(
            data["light_models"][0], self.schemas["light_models"], self.schemas["light_models"]
        )
        inst_errors = validate_schema(
            data["lab_instances"][0], self.schemas["lab_instances"], self.schemas["lab_instances"]
        )
        self.assertEqual(model_errors, [])
        self.assertEqual(inst_errors, [])
        # 全套：schema 层 / 真实性规则层 / 一致性层 / validate_all
        self.assertEqual(validate_schema_layer(data, self.schemas), [])
        self.assertEqual(validate_reality_levels(data), [])
        self.assertEqual(validate_consistency(data), [])
        self.assertEqual(validate_all(data, self.schemas), [])

    def test_b_level_negative_cases(self):
        cases = (
            ("缺 method", lambda m: m["approximation"].pop("method")),
            ("缺 failure_boundary", lambda m: m["approximation"].pop("failure_boundary")),
            ("approximation 混入未知字段", lambda m: m["approximation"].update(extra="x")),
            ("B 级缺整个 approximation", lambda m: m.pop("approximation")),
            ("B 级携带 A 级绝对量", lambda m: m["radiometry"].update(flux_lm=999.0)),
        )
        for name, mutate in cases:
            with self.subTest(case=name):
                data = self._mutated()
                model = self._b_model()
                mutate(model)
                data["light_models"][0] = model
                data["lab_instances"][0] = self._b_instance()
                errs = validate_schema_layer(data, self.schemas) + validate_reality_levels(data)
                self.assertTrue(errs, f"{name} 未被检出")

    def test_b_level_instance_with_radiometry_is_rejected(self):
        data = self._mutated()
        data["light_models"][0] = self._b_model()
        inst = self._b_instance()
        inst["radiometry"] = {"flux_lm": 999.0}  # Instance 挂 A 级绝对量
        data["lab_instances"][0] = inst
        errs = validate_schema_layer(data, self.schemas) + validate_reality_levels(data)
        self.assertTrue(
            any("radiometry" in e or "不允许的字段" in e for e in errs), errs
        )

    def test_b_level_absolute_quantities_rejected_by_schema_layer(self):
        """B 级不得携带 A 级绝对量：纯 Schema 层必须拦住，不能只靠一致性层兜底。

        这条是 v0.7.0 S1 最终收尾补齐的一致性缺口：`_reality_b` 会报「B 级不得携带
        A 级绝对量字段」，但若 Schema 层不设同样的约束，非法 B 级数据在只跑
        `validate_schema()` 时会被放行，两层口径不一致。
        """
        schema = self.schemas["light_models"]
        good = self._b_model()
        # 合法 B 级 model：纯 Schema 层零错误
        self.assertEqual(validate_schema(good, schema, schema), [])
        cases = (
            ("radiometry.flux_lm", lambda m: m["radiometry"].update(flux_lm=123.0)),
            ("radiometry.radiance", lambda m: m["radiometry"].update(radiance=1.0)),
            ("radiometry.illuminance_lux", lambda m: m["radiometry"].update(illuminance_lux=1.0)),
            ("radiometry.calibration", lambda m: m["radiometry"].update(calibration={"instrument": "X"})),
            ("geometry", lambda m: m.update(geometry={"unit_kind": "illustrative"})),
            ("optical.photometry.table", lambda m: m["optical"]["photometry"].update(table=[{"a": 1}])),
            ("optical.polarization.extinction_ratio",
             lambda m: m["optical"]["polarization"].update(extinction_ratio=2.0)),
        )
        for needle, mutate in cases:
            with self.subTest(field=needle):
                bad = copy.deepcopy(good)
                mutate(bad)
                errs = validate_schema(bad, schema, schema)
                self.assertTrue(errs, f"{needle}: 纯 Schema 层未拦截 B 级绝对量")
                self.assertTrue(any(needle.split(".")[-1] in e for e in errs), errs)
                # 一致性层同样要报，两层口径一致
                self.assertTrue(
                    any("不得携带 A 级绝对量" in e for e in validate_reality_levels(
                        {**self._mutated(), "light_models": [bad]})),
                    f"{needle}: 一致性层未报",
                )

    def test_repo_c_level_data_still_valid(self):
        # 严禁把 C 级真源升级为 A/B：8/8/8 仍全 C、绝对量全 null、validate_all 通过
        self.assertEqual(validate_all(self.data, self.schemas), [])
        for key in ("light_types", "light_models", "lab_instances"):
            self.assertEqual(len(self.data[key]), 8, key)
            self.assertTrue(all(it["reality_level"] == "C" for it in self.data[key]), key)
        for model in self.data["light_models"]:
            for path in ABSOLUTE_NULL_PATHS:
                self.assertIsNone(get_path(model, path), f"{model['model_id']} 的 {path}")
            self.assertNotIn("approximation", model)
        for inst in self.data["lab_instances"]:
            self.assertNotIn("approximation", inst)


# ── S1 最终收尾 P0：SpectralCurve 的 B 级规则（只允许相对量）──────────
class TestSpectralCurveBLevel(RegistryTestBase):
    """S1 **支持** B 级 SpectralCurve，但只允许相对量表达。

    口径（Schema 与一致性层双层一致）：
      - B 级必须提供 approximation.method + approximation.failure_boundary；
      - B 级 kind 只允许 relative_spd / filter_transmittance / sensor_qe；
      - B 级 values.unit 只允许 relative / 1 / e-/photon；
      - B 级禁用绝对光谱辐照度、绝对光谱辐亮度（及其单位）；
      - B 级禁用绝对不确定度（不得冒充 A 级标定）。
    本轮只建立**准入规则**，真源 spectral_curves 保持空集合。
    """

    def _schema_errors(self, curve):
        schema = self.schemas["spectral_curves"]
        return validate_schema(curve, schema, schema)

    def _reality_errors(self, curve):
        data = self._mutated()
        data["spectral_curves"] = [curve]
        return validate_reality_levels(data)

    def test_s1_supports_b_level_spectral_curve(self):
        """合法 B 级曲线：三种相对量 kind 都要真实通过 Schema 与一致性校验。

        B 级 values.unit 只能是 relative（相对量），uncertainty.kind 只能是 relative。
        """
        for kind in ("relative_spd", "filter_transmittance", "sensor_qe"):
            with self.subTest(kind=kind):
                curve = _b_spectral_curve(kind=kind, unit="relative")
                self.assertEqual(self._schema_errors(curve), [], kind)
                self.assertEqual(self._reality_errors(curve), [], kind)

    def test_b_level_curve_requires_approximation(self):
        """缺 approximation / method / failure_boundary 必须失败（两层都拦）。"""
        cases = (
            ("缺整个 approximation", lambda c: c.pop("approximation")),
            ("缺 method", lambda c: c["approximation"].pop("method")),
            ("缺 failure_boundary", lambda c: c["approximation"].pop("failure_boundary")),
        )
        for name, mutate in cases:
            with self.subTest(case=name):
                curve = _b_spectral_curve()
                mutate(curve)
                self.assertTrue(self._schema_errors(curve), f"{name}: Schema 层未拦截")
                self.assertTrue(self._reality_errors(curve), f"{name}: 一致性层未拦截")

    def test_b_level_curve_rejects_absolute_kind_and_unit(self):
        """B 级禁用绝对光谱 kind 与一切非 relative 单位（两层都拦）。

        B 级 values.unit 只允许 relative，因此绝对辐照度 / 绝对辐亮度单位必须被拒；
        「1」（滤光片透过率）与「e-/photon」（QE）虽非绝对光谱单位，B 级同样不得使用
        （相对表达统一用 relative，绝对标定必须 A 级）。
        """
        cases = (
            ("绝对光谱辐照度 kind", "kind", "absolute_spectral_irradiance"),
            ("绝对光谱辐亮度 kind", "kind", "absolute_spectral_radiance"),
            ("绝对光谱辐照度单位", "values.unit", "W*m^-2*nm^-1"),
            ("绝对光谱辐亮度单位", "values.unit", "W*sr^-1*m^-2*nm^-1"),
            ("非 relative 的无量纲单位", "values.unit", "1"),
            ("非 relative 的 QE 单位", "values.unit", "e-/photon"),
        )
        for name, where, value in cases:
            with self.subTest(case=name):
                curve = _b_spectral_curve()
                if where == "kind":
                    curve["kind"] = value
                else:
                    curve["values"]["unit"] = value
                self.assertTrue(self._schema_errors(curve), f"{name}: Schema 层未拦截")
                self.assertTrue(self._reality_errors(curve), f"{name}: 一致性层未拦截")

    def test_b_level_curve_rejects_empty_approximation_fields(self):
        """approximation.method / failure_boundary 为空字符串也必须被拒（两层都拦）。"""
        for field in ("method", "failure_boundary"):
            with self.subTest(field=field):
                curve = _b_spectral_curve()
                curve["approximation"][field] = ""
                self.assertTrue(self._schema_errors(curve), f"{field} 为空：Schema 层未拦截")
                self.assertTrue(self._reality_errors(curve), f"{field} 为空：一致性层未拦截")

    def test_c_level_curve_still_passes(self):
        """C 级现有合法样本继续通过（B 级收紧不得误伤 C 级）。"""
        curve = _b_spectral_curve(level="C", with_approximation=False)
        self.assertEqual(self._schema_errors(curve), [])
        self.assertEqual(self._reality_errors(curve), [])

    def test_a_level_absolute_unit_definitions_intact(self):
        """A 级 Schema 原有绝对单位 / 绝对 kind 定义不得被误删或误收窄。"""
        schema = self.schemas["spectral_curves"]
        unit_enum = schema["properties"]["values"]["properties"]["unit"]["enum"]
        self.assertEqual(sorted(unit_enum), sorted([
            "relative", "W*m^-2*nm^-1", "W*sr^-1*m^-2*nm^-1", "1", "e-/photon",
        ]), "A 级绝对单位定义被误改")
        kind_enum = schema["properties"]["kind"]["enum"]
        self.assertEqual(sorted(kind_enum), sorted([
            "relative_spd", "absolute_spectral_irradiance", "absolute_spectral_radiance",
            "filter_transmittance", "sensor_qe",
        ]), "A 级绝对 kind 定义被误改")
        # A 级绝对曲线仍可通过两层校验
        curve = _b_spectral_curve(kind="absolute_spectral_irradiance",
                                  unit="W*m^-2*nm^-1", uncertainty_kind="absolute",
                                  level="A")
        curve["source"] = {"reality_level": "A", "ref": "DS-001",
                           "instrument": "X", "cal_date": "2026-01-01"}
        curve["approximation"] = None
        self.assertEqual(self._schema_errors(curve), [])
        self.assertEqual(self._reality_errors(curve), [])

    def test_b_level_curve_rejects_absolute_uncertainty(self):
        """B 级不得用绝对不确定度冒充 A 级标定（两层都拦）。"""
        curve = _b_spectral_curve(uncertainty_kind="absolute")
        self.assertTrue(self._schema_errors(curve), "Schema 层未拦截绝对不确定度")
        errs = self._reality_errors(curve)
        self.assertTrue(any("绝对不确定度" in e for e in errs), errs)

    def test_b_level_curve_requires_kind_unit_uncertainty(self):
        """B 级曲线必须声明 kind / values.unit / uncertainty.kind（缺一即失败）。"""
        for where in ("kind", "values", "uncertainty"):
            with self.subTest(missing=where):
                curve = _b_spectral_curve()
                curve.pop(where)
                self.assertTrue(self._schema_errors(curve), f"缺 {where}: Schema 层未拦截")
                self.assertTrue(self._reality_errors(curve), f"缺 {where}: 一致性层未拦截")


    def test_repo_spectral_curves_still_empty(self):
        """真源 spectral_curves 必须保持空集合，不得填入假光谱数据。"""
        self.assertEqual(self.data["spectral_curves"], [])
        raw = json.loads((DATA_DIR / "spectral_curves.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["spectral_curves"], [])
        self.assertEqual(raw["schema_version"], self.data["schema_version"])


# ── S1 P1-01：A 级几何必须真实测量 ───────────────────────────────────
class TestALevelMeasuredGeometry(RegistryTestBase):
    """P1-01：A 级 LightModel 的几何必须是真实实测（measured_mm），禁止 illustrative。"""

    def _a_model(self, **overrides):
        return _to_a_level(self.data["light_models"][0], **overrides)

    def _schema_errors(self, model):
        schema = self.schemas["light_models"]
        return validate_schema(model, schema, schema)

    def _reality_errors(self, model):
        data = self._mutated()
        data["light_models"][0] = model
        for inst in data["lab_instances"]:
            if inst["model_id"] == "UNVERIFIED::RS":
                inst["model_id"] = model["model_id"]
        return validate_reality_levels(data) + validate_consistency(data)

    def test_legal_a_level_geometry_passes_both_layers(self):
        """合法 A 级实测几何（measured_mm + *_mm 尺寸）两层零错误。"""
        model = self._a_model()
        self.assertEqual(self._schema_errors(model), [])
        self.assertEqual(self._reality_errors(model), [])

    def test_a_level_geometry_rejects_illustrative(self):
        """A 级禁止 illustrative 示意几何（两层都拦）。"""
        model = self._a_model(geometry={"unit_kind": "illustrative", "radius_u": 38.0})
        self.assertTrue(self._schema_errors(model), "Schema 层未拦截 A 级 illustrative 几何")
        errs = self._reality_errors(model)
        self.assertTrue(any("measured_mm" in e for e in errs), errs)

    def test_a_level_geometry_requires_mm_field_naming(self):
        """实测尺寸字段必须带 _mm 命名（两层都拦）。"""
        model = self._a_model(geometry={"unit_kind": "measured_mm", "radius": 38.0})
        self.assertTrue(self._schema_errors(model), "Schema 层未拦截非 _mm 命名字段")
        errs = self._reality_errors(model)
        self.assertTrue(any("_mm" in e for e in errs), errs)

    def test_a_level_geometry_rejects_negative_and_non_numeric(self):
        """实测尺寸必须是非负数值（两层都拦）。"""
        for name, geometry in (
            ("负值", {"unit_kind": "measured_mm", "radius_mm": -1.0}),
            ("非数值", {"unit_kind": "measured_mm", "radius_mm": "38"}),
        ):
            with self.subTest(case=name):
                model = self._a_model(geometry=geometry)
                self.assertTrue(self._schema_errors(model), f"{name}: Schema 层未拦截")
                self.assertTrue(self._reality_errors(model), f"{name}: 一致性层未拦截")

    def test_a_level_geometry_allows_count_fields(self):
        """计数类字段（*_count / count）无量纲，允许存在（不得误伤）。"""
        model = self._a_model(geometry={"unit_kind": "measured_mm", "radius_mm": 38.0,
                                        "led_count": 12})
        self.assertEqual(self._schema_errors(model), [])
        self.assertEqual(self._reality_errors(model), [])

    def test_a_level_geometry_requires_at_least_one_measured_dimension(self):
        """A 级几何至少要有一个实测尺寸字段（unit_kind / note / 计数字段都不算）。"""
        cases = (
            ("只有 unit_kind", {"unit_kind": "measured_mm"}),
            ("unit_kind + note", {"unit_kind": "measured_mm", "note": "占位"}),
            ("unit_kind + 计数字段", {"unit_kind": "measured_mm", "led_count": 12}),
            ("unit_kind + 示意命名尺寸", {"unit_kind": "measured_mm", "radius_u": 38.0}),
        )
        for name, geometry in cases:
            with self.subTest(case=name):
                model = self._a_model(geometry=geometry)
                self.assertTrue(self._schema_errors(model), f"{name}: Schema 层未拦截")
                errs = self._reality_errors(model)
                self.assertTrue(any("实测尺寸" in e for e in errs), f"{name}: {errs}")

    def test_a_level_geometry_measured_dimension_satisfies_requirement(self):
        """含一个合法实测尺寸（*_mm 或 *_mm2）时两层都通过（正例）。"""
        for name, geometry in (
            ("radius_mm", {"unit_kind": "measured_mm", "radius_mm": 38.0}),
            ("area_mm2", {"unit_kind": "measured_mm", "area_mm2": 452.0}),
            ("多字段 + 计数", {"unit_kind": "measured_mm", "radius_mm": 38.0,
                               "thickness_mm": 2.5, "led_count": 12}),
        ):
            with self.subTest(case=name):
                model = self._a_model(geometry=geometry)
                self.assertEqual(self._schema_errors(model), [], name)
                self.assertEqual(self._reality_errors(model), [], name)


# ── S1 P1-02：A 级绝对测量证据（最小测量集）────────────────────────
class TestALevelAbsoluteEvidence(RegistryTestBase):
    """P1-02：A 级 LightModel 的最小测量集——数值 / 单位 / 校准溯源 / 不确定度。"""

    def _a_model(self, **overrides):
        return _to_a_level(self.data["light_models"][0], **overrides)

    def _schema_errors(self, model):
        schema = self.schemas["light_models"]
        return validate_schema(model, schema, schema)

    def _reality_errors(self, model):
        data = self._mutated()
        data["light_models"][0] = model
        for inst in data["lab_instances"]:
            if inst["model_id"] == "UNVERIFIED::RS":
                inst["model_id"] = model["model_id"]
        return validate_reality_levels(data) + validate_consistency(data)

    def test_legal_a_level_sample_passes_both_layers(self):
        """合法 A 级样本必须真实通过 Schema 与业务一致性两层校验。"""
        model = self._a_model()
        self.assertEqual(self._schema_errors(model), [])
        self.assertEqual(self._reality_errors(model), [])

    def test_a_level_requires_at_least_one_measured_absolute_quantity(self):
        """三种绝对量全为 null → 最小测量集缺失（两层都拦）。"""
        model = self._a_model(radiometry={
            "flux_lm": None, "radiance": None, "illuminance_lux": None,
            "calibration": {"instrument": "X", "cal_date": "2026-01-01",
                            "units": {"flux_lm": "lm"}},
            "uncertainty": {"kind": "relative", "value": 0.05, "coverage": 2.0},
        })
        self.assertTrue(self._schema_errors(model), "Schema 层未拦截最小测量集缺失")
        errs = self._reality_errors(model)
        self.assertTrue(any("最小测量集" in e for e in errs), errs)

    def test_a_level_requires_uncertainty(self):
        """缺 uncertainty / 缺 kind / value / coverage → 必须失败（两层都拦）。"""
        cases = (
            ("缺整个 uncertainty", lambda m: m["radiometry"].pop("uncertainty")),
            ("缺 kind", lambda m: m["radiometry"]["uncertainty"].pop("kind")),
            ("缺 value", lambda m: m["radiometry"]["uncertainty"].pop("value")),
            ("缺 coverage", lambda m: m["radiometry"]["uncertainty"].pop("coverage")),
        )
        for name, mutate in cases:
            with self.subTest(case=name):
                model = self._a_model()
                mutate(model)
                self.assertTrue(self._schema_errors(model), f"{name}: Schema 层未拦截")
                errs = self._reality_errors(model)
                self.assertTrue(any("uncertainty" in e for e in errs), f"{name}: {errs}")

    def test_a_level_uncertainty_value_and_coverage_must_be_numeric(self):
        """A 级 uncertainty 的 value / coverage 必须是非负数值（不允许 null / 负数）。"""
        cases = (
            ("value=null", "value", None),
            ("coverage=null", "coverage", None),
            ("value 为负", "value", -0.01),
            ("coverage 为负", "coverage", -1),
            ("value 非数值", "value", "5%"),
        )
        for name, key, bad in cases:
            with self.subTest(case=name):
                model = self._a_model()
                model["radiometry"]["uncertainty"][key] = bad
                self.assertTrue(self._schema_errors(model), f"{name}: Schema 层未拦截")
                errs = self._reality_errors(model)
                self.assertTrue(any(key in e for e in errs), f"{name}: {errs}")

    def test_a_level_uncertainty_legal_values_pass_both_layers(self):
        """合法的不确定度数值（正例）两层都通过。"""
        for value, coverage in ((0.05, 2.0), (0.0, 1.0), (12.5, 3.0)):
            with self.subTest(value=value, coverage=coverage):
                model = self._a_model()
                model["radiometry"]["uncertainty"]["value"] = value
                model["radiometry"]["uncertainty"]["coverage"] = coverage
                self.assertEqual(self._schema_errors(model), [])
                self.assertEqual(self._reality_errors(model), [])

    def test_a_level_requires_calibration_traceability(self):
        """缺 calibration / instrument / cal_date / units → 必须失败（两层都拦）。"""
        cases = (
            ("缺 calibration", lambda m: m["radiometry"].update(calibration=None)),
            ("缺 instrument", lambda m: m["radiometry"]["calibration"].pop("instrument")),
            ("缺 cal_date", lambda m: m["radiometry"]["calibration"].pop("cal_date")),
            ("缺 units", lambda m: m["radiometry"]["calibration"].pop("units")),
        )
        for name, mutate in cases:
            with self.subTest(case=name):
                model = self._a_model()
                mutate(model)
                self.assertTrue(self._schema_errors(model), f"{name}: Schema 层未拦截")
                errs = self._reality_errors(model)
                self.assertTrue(any("calibration" in e for e in errs), f"{name}: {errs}")

    def test_a_level_requires_unit_for_measured_quantity(self):
        """被实测的量必须有单位声明（units 缺该量 → 两层都拦）。"""
        model = self._a_model()
        model["radiometry"]["calibration"]["units"] = {"radiance": "W*sr^-1*m^-2"}
        self.assertTrue(self._schema_errors(model), "Schema 层未拦截未覆盖被测量量的 units")
        errs = self._reality_errors(model)
        self.assertTrue(any("units" in e for e in errs), errs)
        self.assertTrue(any("flux_lm" in e for e in errs), errs)

    def test_a_level_evidence_refs_required(self):
        """evidence.refs 为空 → 必须失败（两层都拦）。"""
        model = self._a_model(evidence={"refs": []})
        self.assertTrue(self._schema_errors(model), "Schema 层未拦截空 evidence.refs")
        errs = self._reality_errors(model)
        self.assertTrue(any("refs" in e for e in errs), errs)

    def test_a_level_evidence_refs_reject_blank(self):
        """空字符串 / 纯空白 → 两层都拦（不能靠 strip 前的真值判断混过去）。"""
        for name, bad in (("空字符串", ""), ("纯空格", "   "), ("制表符换行", "\t\n")):
            with self.subTest(case=name):
                model = self._a_model(evidence={"refs": [bad]})
                self.assertTrue(self._schema_errors(model), f"{name}: Schema 层未拦截")
                errs = self._reality_errors(model)
                self.assertTrue(any("refs" in e for e in errs), f"{name}: {errs}")

    def test_a_level_evidence_refs_reject_illegal_format(self):
        """中文自由描述 / 含空格 / 符号开头 → 都不是可验证的 URL 或资料编号。"""
        for name, bad in (("中文描述", "尺寸图"), ("含空格", "ref 001"), ("符号开头", "-DS-001")):
            with self.subTest(case=name):
                model = self._a_model(evidence={"refs": [bad]})
                self.assertTrue(self._schema_errors(model), f"{name}: Schema 层未拦截")
                errs = self._reality_errors(model)
                self.assertTrue(any("不是可验证" in e for e in errs), f"{name}: {errs}")

    def test_a_level_evidence_refs_accept_url_and_doc_number(self):
        """合法形态不得误伤：官方 URL、内部来源编号、厂商资料编号。"""
        for ref in (
            "https://www.optmv.com/p_bzgy/series_665.html",
            "http://example.com/doc.pdf",
            "DS-001",
            "SRC-OPT-COH-30",
            "OPT-COH30#p12",
        ):
            with self.subTest(ref=ref):
                model = self._a_model(evidence={"refs": [ref]})
                self.assertEqual(self._schema_errors(model), [], f"{ref}: Schema 层误伤")
                self.assertEqual(self._reality_errors(model), [], f"{ref}: 业务层误伤")

    def test_a_level_evidence_refs_schema_and_business_agree(self):
        """同一输入两层必须给出一致结论：合法都过、非法都拒。"""
        legal = ("DS-001", "https://example.com/datasheet.pdf")
        illegal = (
            ("前导空格", " DS-001"),
            ("尾随空格", "DS-001 "),
            ("尾部换行", "DS-001\n"),
            ("尾部 CRLF", "DS-001\r\n"),
            ("尾部制表符", "DS-001\t"),
            ("内嵌 NUL", "DS\x00001"),
            ("超长引用", "A" + "1" * 512),
            ("空字符串", ""),
            ("纯空白", "   "),
        )
        for ref in legal:
            with self.subTest(case=f"合法 {ref!r}"):
                model = self._a_model(evidence={"refs": [ref]})
                self.assertEqual(self._schema_errors(model), [], f"{ref!r}: Schema 误伤")
                self.assertEqual(self._reality_errors(model), [], f"{ref!r}: 业务层误伤")
        for name, ref in illegal:
            with self.subTest(case=f"非法 {name}"):
                model = self._a_model(evidence={"refs": [ref]})
                schema_errs = self._schema_errors(model)
                reality_errs = self._reality_errors(model)
                self.assertTrue(schema_errs, f"{name}: Schema 层未拒绝")
                self.assertTrue(reality_errs, f"{name}: 业务层未拒绝")
                self.assertEqual(
                    bool(schema_errs), bool(reality_errs), f"{name}: 两层结论不一致"
                )

    def test_a_level_evidence_refs_length_limit(self):
        """超长引用必须因长度被两层拒绝（而不是因形态）。"""
        ref = "A" + "1" * 512  # 513 字符，形态合法
        model = self._a_model(evidence={"refs": [ref]})
        schema_errs = self._schema_errors(model)
        reality_errs = self._reality_errors(model)
        self.assertTrue(any("512" in e for e in schema_errs), schema_errs)
        self.assertTrue(any("512" in e for e in reality_errs), reality_errs)

    def test_a_level_evidence_refs_boundary_length_accepted(self):
        """恰好 512 字符的合法引用必须通过两层（边界值不得误伤）。"""
        ref = "A" + "1" * 511  # 512 字符
        model = self._a_model(evidence={"refs": [ref]})
        self.assertEqual(len(ref), 512)
        self.assertEqual(self._schema_errors(model), [])
        self.assertEqual(self._reality_errors(model), [])

    def test_a_level_evidence_refs_trailing_whitespace_rejected_both_layers(self):
        """前导/尾随空白不得只被 Schema 拒绝而被业务层放过（原 P0）。"""
        for ref in (" DS-001", "DS-001 ", "\tDS-001"):
            with self.subTest(ref=ref):
                model = self._a_model(evidence={"refs": [ref]})
                self.assertTrue(self._schema_errors(model), f"{ref!r}: Schema 未拒")
                self.assertTrue(self._reality_errors(model), f"{ref!r}: 业务层未拒")


# ── S1 收尾第 2 项：A/B/C 真实性约束四实体统一 ─────────────────────
class TestRealityLevels(RegistryTestBase):
    def test_c_level_types_models_instances_all_pass(self):
        for key in ("light_types", "light_models", "lab_instances"):
            self.assertEqual(len(self.data[key]), 8, key)
            self.assertTrue(all(it["reality_level"] == "C" for it in self.data[key]), key)
        self.assertEqual(validate_reality_levels(self.data), [])
        self.assertEqual(validate_consistency(self.data), [])

    def test_lab_instance_enum_contains_b(self):
        enum = self.schemas["lab_instances"]["properties"]["reality_level"]["enum"]
        self.assertEqual(sorted(enum), ["A", "B", "C"])

    def test_a_level_positive_and_negative(self):
        data = self._mutated()
        data["light_models"][0] = _to_a_level(data["light_models"][0])
        self.assertEqual(validate_reality_levels(data), [])
        # 反例：A 级缺型号字段 / 缺 evidence.refs / 缺 calibration
        cases = (
            ("datasheet_ref", {"datasheet_ref": None}),
            ("refs", {"evidence": {"refs": []}}),
            ("calibration", {"radiometry": {"flux_lm": 1.0, "radiance": None,
                                            "illuminance_lux": None, "calibration": None}}),
        )
        for needle, patch in cases:
            with self.subTest(missing=needle):
                bad = copy.deepcopy(data)
                bad["light_models"][0].update(patch)
                self.assertTrue(any(needle in e for e in validate_reality_levels(bad)))

    def test_b_level_positive_and_negative_three_entities(self):
        data = self._mutated()
        # 三实体（Model / Instance / SpectralCurve）统一走 B 级规则，均为内存构造
        data["light_models"][0]["reality_level"] = "B"
        data["light_models"][0]["approximation"] = {
            "method": "Lambertian 拟合", "failure_boundary": "仅 400-700nm 有效",
        }
        data["lab_instances"][0]["reality_level"] = "B"
        data["lab_instances"][0]["approximation"] = {
            "method": "结构估算", "failure_boundary": "h>120mm 失效",
        }
        data["spectral_curves"] = [_b_spectral_curve()]
        self.assertEqual(validate_reality_levels(data), [])
        # 反例 1：Model 缺 failure_boundary
        bad1 = copy.deepcopy(data)
        del bad1["light_models"][0]["approximation"]["failure_boundary"]
        self.assertTrue(any("failure_boundary" in e for e in validate_reality_levels(bad1)))
        # 反例 2：Instance 携带 A 级绝对量
        bad2 = copy.deepcopy(data)
        bad2["lab_instances"][0]["radiometry"] = {"flux_lm": 999.0}
        self.assertTrue(any("不得携带 A 级绝对量" in e for e in validate_reality_levels(bad2)))
        # 反例 3：SpectralCurve 缺 method（证明规则确已推广到曲线实体）
        bad3 = copy.deepcopy(data)
        bad3["spectral_curves"][0]["approximation"] = {"failure_boundary": "x"}
        self.assertTrue(any("spectral_curves" in e and "approximation.method" in e
                            for e in validate_reality_levels(bad3)))

    def test_unknown_reality_level_rejected_per_entity(self):
        data = self._mutated()
        data["light_models"][0]["reality_level"] = "D"
        data["lab_instances"][0]["reality_level"] = "?"
        data["spectral_curves"] = [{"curve_id": "X", "source": {"reality_level": "Z"}}]
        errs = validate_reality_levels(data)
        for group in ("light_models", "lab_instances", "spectral_curves"):
            self.assertTrue(any(group in e and "未知 reality_level" in e for e in errs), errs)

    def test_c_level_rejects_identity_fields(self):
        data = self._mutated()
        data["light_models"][0]["vendor"] = "FAKE"  # C 级不得有厂商
        self.assertTrue(any("C 级型号身份字段 vendor" in e
                            for e in validate_reality_levels(data)))

    def test_identity_fields_constant(self):
        self.assertEqual(IDENTITY_FIELDS, ("vendor", "model_name", "revision", "datasheet_ref"))


# ── 最终收尾任务 3：A 级证据按实体类型定义 ────────────────────────────
class TestALevelEvidenceRules(RegistryTestBase):
    def test_rules_table_covers_four_entities(self):
        rules = A_LEVEL_EVIDENCE_RULES
        self.assertEqual(
            set(rules),
            {"light_types", "light_models", "lab_instances", "spectral_curves"},
        )
        evidence_sets = []
        for key, cfg in rules.items():
            with self.subTest(entity=key):
                for field in ("applicable", "required_evidence", "scope", "s1_status"):
                    self.assertIn(field, cfg)
                self.assertIsInstance(cfg["applicable"], bool)
                self.assertIsInstance(cfg["required_evidence"], tuple)
                self.assertIsInstance(cfg["scope"], str)
                self.assertIsInstance(cfg["s1_status"], str)
                evidence_sets.append(cfg["required_evidence"])
        self.assertEqual(len(evidence_sets), len(set(evidence_sets)),
                         "四实体专属证据必须两两不同")
        self.assertFalse(rules["light_types"]["applicable"])
        self.assertTrue(rules["light_models"]["applicable"])
        self.assertIn("未开放", rules["lab_instances"]["s1_status"])
        self.assertIn("未开放", rules["spectral_curves"]["s1_status"])
        self.assertTrue(rules["light_models"]["enforced_in_s1"])
        self.assertFalse(rules["lab_instances"]["enforced_in_s1"])
        self.assertFalse(rules["spectral_curves"]["enforced_in_s1"])

    def test_a_level_type_instance_curve_do_not_use_model_fields(self):
        data = self._mutated()
        # 内存构造 A 级（schema 的 const:'C' 不参与此层），验证不套用型号字段
        data["light_types"][0]["reality_level"] = "A"
        data["lab_instances"][0]["reality_level"] = "A"
        data["spectral_curves"] = [{
            "curve_id": "FAKE-A", "source": {"reality_level": "A"},
        }]
        errs = validate_reality_levels(data)
        self.assertEqual(errs, [], f"非型号实体被误套型号级证据：{errs}")
        self.assertFalse(any(
            "vendor" in e or "datasheet_ref" in e or "evidence.refs" in e for e in errs
        ), errs)

    def test_model_specific_evidence_missing_is_reported(self):
        data = self._mutated()
        data["light_models"][0] = _to_a_level(data["light_models"][0])
        self.assertEqual(validate_reality_levels(data), [])
        # 只有 light_models 的专属证据缺失时才报错
        cases = (
            ("instrument", {"radiometry": {
                "flux_lm": 1.0, "radiance": None, "illuminance_lux": None,
                "calibration": {"instrument": None, "cal_date": "2026-01-01",
                                "units": {"flux_lm": "lm"}},
                "uncertainty": {"kind": "relative", "value": 0.05, "coverage": 2.0},
            }}),
            ("evidence.refs", {"evidence": {"refs": []}}),
        )
        for needle, patch in cases:
            with self.subTest(missing=needle):
                bad = copy.deepcopy(data)
                bad["light_models"][0].update(patch)
                errs = validate_reality_levels(bad)
                self.assertTrue(any(needle in e for e in errs), errs)
                self.assertTrue(any("light_models" in e for e in errs), errs)


# ── S1 收尾第 4 项 / 最终收尾任务 4：迁移门禁口径 ─────────────────────
class TestMigrationCoverage(RegistryTestBase):
    def test_coverage_declares_compared_and_uncorrelated_fields(self):
        mod = _load_gen_module()
        buf = io.StringIO()
        with redirect_stdout(buf):
            mismatches = mod.print_migration(self.data)
        out = buf.getvalue()
        self.assertEqual(mismatches, [])
        self.assertIn("0 mismatch", out)
        self.assertIn("有旧值来源字段", out)
        self.assertIn("该范围内可称零漂移", out)
        self.assertIn("不声称零漂移、不编造对照值", out)
        self.assertIn("仅结构校验与自身定义一致性校验", out)
        self.assertIn("静态安装字段覆盖", out)
        self.assertIn("6 项有旧值逐字段对照", out)
        self.assertIn("5 项无旧值对照、仅做结构校验", out)
        for field in mod.LEGACY_COMPARED_FIELDS:
            self.assertIn(field, out)
        for field in mod.STRUCTURE_ONLY_FIELDS:
            self.assertIn(field, out)
        self.assertIn("光谱曲线 0 条", out)
        self.assertIn("未实现", out)
        # 不允许出现无界定的「零漂移」结论
        self.assertNotIn("迁移零漂移", out)
        for line in out.splitlines():
            if "零漂移" in line:
                self.assertTrue(
                    any(k in line for k in ("有旧值来源字段", "该范围内", "不声称零漂移")),
                    f"出现无界定的零漂移结论：{line}",
                )

    def test_static_field_tampering_is_reported(self):
        mod = _load_gen_module()
        cases = (
            ("default_azimuth_deg", lambda i: i.update(default_azimuth_deg=999)),
            ("enabled_default", lambda i: i.update(enabled_default=False)),
            ("allowed_azimuth_range_deg",
             lambda i: i.update(allowed_azimuth_range_deg=[200, -200])),
            ("baseline_orientation",
             lambda i: i["baseline_orientation"].update(pitch_base_deg=45)),
            ("mount_type", lambda i: i.update(mount_type="not_a_mount")),
            ("power_channel", lambda i: i.update(power_channel=-1)),
            ("pending_review", lambda i: i.update(pending_review=["not_a_field"])),
        )
        for field, mutate in cases:
            with self.subTest(field=field):
                data = self._mutated()
                mutate(data["lab_instances"][0])
                errs = mod.check_migration(data)
                self.assertTrue(any(field in e for e in errs), f"{field}: {errs}")

    def test_legacy_azimuth_and_enabled_sources(self):
        mod = _load_gen_module()
        state = mod.parse_web_state(mod.WEB_LAB)
        self.assertEqual(state["default_azimuth_deg"], 0.0)
        self.assertIs(state["enabled_default"], True)


# ── S1 收尾第 5 项：光谱校验边界显式声明 ─────────────────────────────
class TestSpectralScope(RegistryTestBase):
    def test_empty_curve_set_passes_and_scope_declared(self):
        self.assertEqual(self.data["spectral_curves"], [])
        self.assertEqual(validate_all(self.data, self.schemas), [])
        stmt = spectral_scope_statement(0)
        self.assertIn("光谱曲线 0 条", stmt)
        self.assertIn("未实现", stmt)
        self.assertIn("Q4", stmt)
        for item in SPECTRAL_VALIDATION_SCOPE["not_implemented"]:
            self.assertIn(item, stmt)
        self.assertEqual(SPECTRAL_VALIDATION_SCOPE["stage"], "0.7.0-s1")
        self.assertEqual(SPECTRAL_VALIDATION_SCOPE["claim_guard"], "不得据此宣称 Q4 已具备")

    def test_fake_curve_required_fields_detected(self):
        data = self._mutated()
        data["spectral_curves"] = [{"curve_id": "FAKE-1"}]  # 仅内存，不写真源
        errs = validate_schema_layer(data, self.schemas)
        for field in ("kind", "wavelength", "values", "source", "conditions", "uncertainty"):
            with self.subTest(field=field):
                self.assertTrue(any(f"缺少必填字段 '{field}'" in e for e in errs), errs)
        # 完整合规的假曲线（仍只在内存）能通过 schema 层
        full = {
            "curve_id": "FAKE-OK", "kind": "relative_spd",
            "wavelength": {"unit": "nm", "range": [400, 700]},
            "values": {"unit": "relative", "samples": [0.1, 0.2]},
            "source": {"reality_level": "C", "ref": None, "instrument": None, "cal_date": None},
            "conditions": {"geometry": {}, "temperature_K": None,
                           "wavelength_resolution_nm": None},
            "uncertainty": {"kind": "relative", "value": None, "coverage": None},
        }
        data["spectral_curves"] = [full]
        self.assertEqual(validate_schema_layer(data, self.schemas), [])


if __name__ == "__main__":
    unittest.main()
