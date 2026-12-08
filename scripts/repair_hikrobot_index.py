"""修复 Hikrobot 采集数据中的同型号不同产品目录与索引路径。"""
from __future__ import annotations

import json
import os

from collect_hikrobot import CATEGORIES, OUT_ROOT, list_products, collect_one


def rebuild_index() -> dict:
    products = []
    for category in CATEGORIES:
        category_dir = os.path.join(OUT_ROOT, category["key"])
        if not os.path.isdir(category_dir):
            continue
        for folder in sorted(os.listdir(category_dir)):
            product_path = os.path.join(category_dir, folder, "product.json")
            if not os.path.isfile(product_path):
                continue
            with open(product_path, encoding="utf-8") as f:
                product = json.load(f)
            products.append({
                "category": category["key"],
                "model": product.get("model", folder),
                "modelSafe": folder,
                "productId": product.get("productId"),
                "productName": product.get("productName", ""),
                "series": product.get("series", ""),
                "productJson": f"{category['key']}/{folder}/product.json",
                "imageCount": len(product.get("images") or []),
                "specCount": len(product.get("specs") or []),
            })
    index = {
        "brand": "Hikrobot",
        "generatedAt": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "root": "data/hikrobot",
        "categories": [
            {
                "key": c["key"],
                "label": c["label"],
                "total": sum(1 for p in products if p["category"] == c["key"]),
                "collected": sum(1 for p in products if p["category"] == c["key"]),
            }
            for c in CATEGORIES
        ],
        "products": products,
    }
    with open(os.path.join(OUT_ROOT, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    return index


def main() -> int:
    duplicates = {"FV-4024-09RC", "FV-4024-09RM"}
    for category in CATEGORIES:
        records, _ = list_products(category)
        for record in records:
            model = record.get("productModel") or ""
            if model in duplicates:
                print("repair", model, record.get("id"), flush=True)
                collect_one(category, record, OUT_ROOT)
    index = rebuild_index()
    print("index products", len(index["products"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())