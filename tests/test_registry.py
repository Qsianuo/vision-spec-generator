"""v0.7.0 S1 Light Registry 回归测试。

覆盖 9 条校验规则 + 生成同步 + 零数据漂移 + S1 收尾五项修订。
只读测试：不修改仓库任何文件（A/B/C 与光谱假数据均为内存构造）。
"""
from __future__ import annotations

import copy
import dataclasses
import importlib.util
import io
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
    ABSOLUTE_NULL_PATHS, IDENTITY_FIELDS, SPECTRAL_VALIDATION_SCOPE,
    get_path, load_data, load_schemas, spectral_scope_statement, validate_all,
    validate_consistency, validate_reality_levels, validate_schema_layer,
)

DATA_DIR = ROOT / "registry" / "data"
SCHEMA_DIR = ROOT / "registry" / "schema"
GEN_PATH = ROOT / "registry" / "_generated.py"

TYPES = ["RS", "2BS", "HFS", "PHFS", "CO", "DS", "LPG", "TUG"]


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
        a_model = data["light_models"][0]
        a_model.update({
            "model_id": "OPT-TEST-7045",
            "reality_level": "A",
            "vendor": "OPT", "model_name": "RS-7045", "revision": "A",
            "datasheet_ref": "DS-001",
            "geometry": {"unit_kind": "measured_mm", "radius_mm": 38.0},
            "radiometry": {"flux_lm": 1200.0, "radiance": None, "illuminance_lux": None,
                           "calibration": {"instrument": "X", "cal_date": "2026-01-01", "geometry": "G"}},
            # S1 收尾：A 级规则统一后 evidence.refs 必须非空（内存夹具同步补齐）
            "evidence": {"refs": ["DS-001"]},
        })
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

    def test_zero_drift_vs_lab_mount_and_def(self):
        mod = _load_gen_module()
        mismatches = mod.check_migration(self.data)
        self.assertEqual(mismatches, [], f"迁移存在数据漂移：{mismatches}")


# ── S1 收尾第 1 项：$ref 同级约束 + 未知关键字门禁 ──────────────────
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

    def test_ref_sibling_overrides_target(self):
        schema = {
            "type": "object",
            "properties": {"v": {"$ref": "#/definitions/num", "minimum": 10}},
            "definitions": {"num": {"type": "number", "minimum": 0}},
        }
        # 同级 minimum=10 覆盖引用目标 minimum=0
        errs = validate_schema({"v": 5}, schema, schema)
        self.assertTrue(any("minimum 10" in e for e in errs), errs)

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
        data["light_models"][0].update({
            "model_id": "OPT-TEST-7045", "reality_level": "A",
            "vendor": "OPT", "model_name": "RS-7045", "revision": "A",
            "datasheet_ref": "DS-001",
            "geometry": {"unit_kind": "measured_mm", "radius_mm": 38.0},
            "radiometry": {"flux_lm": 1200.0, "radiance": None, "illuminance_lux": None,
                           "calibration": {"instrument": "X", "cal_date": "2026-01-01"}},
            "evidence": {"refs": ["DS-001"]},
        })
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
        data["spectral_curves"] = [{
            "curve_id": "FAKE-B", "source": {"reality_level": "B"},
            "approximation": {"method": "相对 SPD 缩放", "failure_boundary": "禁外推"},
        }]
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


# ── S1 收尾第 4 项：迁移门禁覆盖静态安装字段 ─────────────────────────
class TestMigrationCoverage(RegistryTestBase):
    def test_coverage_declares_compared_and_uncorrelated_fields(self):
        mod = _load_gen_module()
        buf = io.StringIO()
        with redirect_stdout(buf):
            mismatches = mod.print_migration(self.data)
        out = buf.getvalue()
        self.assertEqual(mismatches, [])
        self.assertIn("0 mismatch", out)
        self.assertIn("静态安装字段覆盖", out)
        self.assertIn("6 项有旧值逐字段对照", out)
        self.assertIn("5 项无旧值对照、仅做结构校验", out)
        for field in mod.LEGACY_COMPARED_FIELDS:
            self.assertIn(field, out)
        for field in mod.STRUCTURE_ONLY_FIELDS:
            self.assertIn(field, out)
        self.assertIn("光谱曲线 0 条", out)
        self.assertIn("未实现", out)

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
