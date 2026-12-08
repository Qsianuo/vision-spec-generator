import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestInteractiveAssets(unittest.TestCase):
    def test_scene_tour_module_exists(self):
        path = os.path.join(ROOT, "web", "js", "scene-tour.js")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as f:
            self.assertIn("window.SceneTour", f.read())

    def test_gesture_module_exists(self):
        path = os.path.join(ROOT, "web", "js", "gesture-control.js")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as f:
            self.assertIn("window.GestureControl", f.read())

    def test_mediapipe_assets_exist(self):
        base = os.path.join(ROOT, "web", "vendor", "mediapipe")
        for rel in (
            "vision_bundle.mjs",
            os.path.join("wasm", "vision_wasm_internal.js"),
            os.path.join("wasm", "vision_wasm_internal.wasm"),
            "hand_landmarker.task",
        ):
            self.assertTrue(os.path.isfile(os.path.join(base, rel)), rel)

    def test_product_import_module_exists(self):
        path = os.path.join(ROOT, "web", "js", "product-import.js")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as f:
            self.assertIn("ProductImport", f.read())

    def test_shadow_profile_module_exists(self):
        path = os.path.join(ROOT, "web", "js", "shadow-profile.js")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("ShadowProfile", content)
        for series in ("RS", "2BS", "HFS", "PHFS", "CO", "DS", "LPG", "TUG"):
            self.assertIn(series, content)

    def test_lab_references_scene_tour(self):
        with open(os.path.join(ROOT, "web", "lab.html"), encoding="utf-8") as f:
            self.assertIn('<script src="/js/scene-tour.js"></script>', f.read())

    def test_lab_references_product_and_shadow_scripts(self):
        with open(os.path.join(ROOT, "web", "lab.html"), encoding="utf-8") as f:
            content = f.read()
        self.assertIn('<script src="/js/product-import.js"></script>', content)
        self.assertIn('<script src="/js/shadow-profile.js"></script>', content)

    def test_exploded_references_gesture_control(self):
        with open(os.path.join(ROOT, "web", "exploded.html"), encoding="utf-8") as f:
            self.assertIn('<script src="/js/gesture-control.js"></script>', f.read())

    def test_docs_lab_references_relative_scene_tour(self):
        with open(os.path.join(ROOT, "docs", "lab.html"), encoding="utf-8") as f:
            content = f.read()
        self.assertIn('<script src="js/scene-tour.js"></script>', content)
        self.assertIn('<script src="js/product-import.js"></script>', content)
        self.assertIn('<script src="js/shadow-profile.js"></script>', content)
        for name in ("scene-tour.js", "product-import.js", "shadow-profile.js"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", "js", name)))


if __name__ == "__main__":
    unittest.main()