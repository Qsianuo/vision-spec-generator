#!/usr/bin/env python3
"""以 web/lab.html 为唯一真源，生成 docs/lab.html（GitHub Pages 静态版）。

背景：web/ 与 docs/ 是同一套 UI 的两份副本，此前靠手工同步，
每次改几何都要在两套行号体系里重复改，已经漏过一次（docs 停留在旧几何）。
这里把两版的固定差异收敛成 4 条确定性替换，其余内容逐字继承。

用法：
  python scripts/build_docs.py           # 重新生成 docs/lab.html
  python scripts/build_docs.py --check   # 只校验产物是否已同步（CI 用）
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "web" / "lab.html"
DST = ROOT / "docs" / "lab.html"
BENCH_SRC = ROOT / "web" / "bench-data.js"
BENCH_DST = ROOT / "docs" / "bench-data.js"
SCENE_TOUR_SRC = ROOT / "web" / "js" / "scene-tour.js"
SCENE_TOUR_DST = ROOT / "docs" / "js" / "scene-tour.js"
PRODUCT_IMPORT_SRC = ROOT / "web" / "js" / "product-import.js"
PRODUCT_IMPORT_DST = ROOT / "docs" / "js" / "product-import.js"
SHADOW_PROFILE_SRC = ROOT / "web" / "js" / "shadow-profile.js"
SHADOW_PROFILE_DST = ROOT / "docs" / "js" / "shadow-profile.js"

# (旧文本, 新文本, 说明)。每条必须唯一命中，否则直接失败，避免静默生成错页。
REPLACEMENTS: list[tuple[str, str, str]] = [
    (
        "<title>光学实验室 · 打光调试</title>",
        "<title>光学实验室 · 打光调试（在线静态版）</title>",
        "标题标注静态版",
    ),
    (
        '<script src="/vendor/three.min.js"></script>\n<script src="/bench-data.js"></script>\n<script src="/js/scene-tour.js"></script>\n<script src="/js/product-import.js"></script>\n<script src="/js/shadow-profile.js"></script>',
        '<script src="vendor/three.min.js"></script>\n<script src="lab-data.js"></script>\n<script src="bench-data.js"></script>\n<script src="js/scene-tour.js"></script>\n<script src="js/product-import.js"></script>\n<script src="js/shadow-profile.js"></script>',
        "three / 交互脚本改相对路径并引入两份静态数据层",
    ),
    (
        """async function fetchLab(series) {
  try {
    const res = await fetch('/api/lab?series=' + encodeURIComponent(series) +
      '&fov=' + S.fovW + 'x' + S.fovH + '&wd=' + S.wd);
    return await res.json();
  } catch (err) { return null; }
}""",
        """async function fetchLab(series) {
  // 静态站（GitHub Pages）：数据由 lab-data.js 本地生成，
  // 与 core/scene.py::build_lab 的返回值逐字段等价，无需 Python 后端。
  return LabData.buildLab(series, S.fovW, S.fovH, 'area', S.wd);
}""",
        "/api/lab 改 LabData.buildLab",
    ),
    (
        """fetch('/api/version').then(r => r.json()).then(d => { $('ver').textContent = d.version || ''; }).catch(() => {});""",
        """$('ver').textContent = LabData.version;""",
        "/api/version 改 LabData.version",
    ),
]


def build(text: str) -> str:
    for old, new, desc in REPLACEMENTS:
        hits = text.count(old)
        if hits != 1:
            raise SystemExit(f"[build_docs] 锚点「{desc}」匹配 {hits} 处，期望 1 处，已中止")
        text = text.replace(old, new)
    leftovers = [p for p in ("/api/lab", "/api/version", "/bench-data.js", "/js/scene-tour.js", "/js/product-import.js", "/js/shadow-profile.js") if p in text]
    if leftovers:
        raise SystemExit(f"[build_docs] 产物仍含动态接口引用：{', '.join(leftovers)}")
    return text


def main(argv: list[str]) -> int:
    for source in (SRC, BENCH_SRC, SCENE_TOUR_SRC, PRODUCT_IMPORT_SRC, SHADOW_PROFILE_SRC):
        if not source.exists():
            raise SystemExit(f"[build_docs] 真源不存在：{source}")
    out = build(SRC.read_text(encoding="utf-8"))
    bench_data = BENCH_SRC.read_text(encoding="utf-8")
    modules = {
        "scene-tour.js": (SCENE_TOUR_SRC, SCENE_TOUR_DST),
        "product-import.js": (PRODUCT_IMPORT_SRC, PRODUCT_IMPORT_DST),
        "shadow-profile.js": (SHADOW_PROFILE_SRC, SHADOW_PROFILE_DST),
    }

    if "--check" in argv:
        current = DST.read_text(encoding="utf-8") if DST.exists() else ""
        current_bench = BENCH_DST.read_text(encoding="utf-8") if BENCH_DST.exists() else ""
        stale = []
        if current != out:
            stale.append("docs/lab.html")
        if current_bench != bench_data:
            stale.append("docs/bench-data.js")
        for name, (src, dst) in modules.items():
            if not dst.exists() or dst.read_text(encoding="utf-8") != src.read_text(encoding="utf-8"):
                stale.append("docs/js/" + name)
        if stale:
            print("[build_docs] 以下产物未同步，请运行 python scripts/build_docs.py：" + "、".join(stale))
            return 1
        print("[build_docs] docs/lab.html、docs/bench-data.js 与 docs/js/* 交互脚本已同步")
        return 0

    DST.write_text(out, encoding="utf-8", newline="\n")
    BENCH_DST.write_text(bench_data, encoding="utf-8", newline="\n")
    for name, (src, dst) in modules.items():
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    print(f"[build_docs] 已生成 docs/lab.html（{len(out)} 字符）、docs/bench-data.js（{len(bench_data)} 字符）与 docs/js/*（{len(modules)} 个交互脚本）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
