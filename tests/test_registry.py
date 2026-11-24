"""v0.7.0 S1 Light Registry 回归测试。

覆盖 9 条校验规则 + 生成同步 + 零数据漂移。只读测试：不修改仓库任何文件。
"""
from __future__ import annotations

import copy
import dataclasses
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import registry  # noqa: E402
from registry import (  # noqa: E402
    UnknownTypeError, get_registry,
)
from registry.validation import (  # noqa: E402
    ABSOLUTE_NULL_PATHS, get_path, load_data, load_schemas, validate_all,
    validate_consistency, validate_schema_layer,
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


if __name__ == "__main__":
    unittest.main()
