"""校验 data/hikrobot 资料集的完整性与可追溯性。"""
from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "hikrobot")


def main() -> int:
    index_path = os.path.join(DATA, "index.json")
    if not os.path.exists(index_path):
        raise SystemExit("缺少 data/hikrobot/index.json，请先运行采集脚本")
    with open(index_path, encoding="utf-8") as f:
        index = json.load(f)

    errors = []
    missing_images = []
    counts = Counter()
    spec_total = 0
    image_total = 0
    seen_models = set()
    for item in index.get("products", []):
        category = item.get("category", "")
        model = item.get("model", "")
        counts[category] += 1
        key = (category, model)
        if key in seen_models:
            errors.append(f"重复型号: {category}/{model}")
        seen_models.add(key)

        model_dir = os.path.join(DATA, category, item.get("modelSafe") or model)
        product_path = os.path.join(model_dir, "product.json")
        if not os.path.exists(product_path):
            errors.append(f"缺少 product.json: {product_path}")
            continue
        try:
            with open(product_path, encoding="utf-8") as f:
                product = json.load(f)
        except Exception as exc:
            errors.append(f"product.json 解析失败: {product_path}: {exc}")
            continue
        specs = product.get("specs") or []
        images = product.get("images") or []
        spec_total += len(specs)
        image_total += len(images)
        if not specs:
            errors.append(f"无参数: {category}/{model}")
        has_front = any("front" in (img.get("views") or []) for img in images)
        if not images:
            missing_images.append(f"{category}/{model}: 无任何图片")
        elif not has_front:
            missing_images.append(f"{category}/{model}: 无 front 视图")
        for img in images:
            path = img.get("path", "")
            full = os.path.join(ROOT, path.replace("/", os.sep))
            if not path or not os.path.exists(full) or os.path.getsize(full) == 0:
                errors.append(f"图片缺失/为空: {category}/{model}: {path}")
            if not img.get("sourceUrl"):
                errors.append(f"图片无官网来源: {category}/{model}: {path}")

    report = {
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "counts": {
            "cameras": counts.get("cameras", 0),
            "lenses": counts.get("lenses", 0),
            "total": sum(counts.values()),
        },
        "specsTotal": spec_total,
        "imagesTotal": image_total,
        "missingImages": missing_images,
        "errors": errors,
    }
    out = os.path.join(DATA, "validation_report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2)[:4000])
    print("report:", out)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())