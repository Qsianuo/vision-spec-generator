"""采集海康机器人官网工业相机与镜头产品资料。

用法：
  python scripts/collect_hikrobot.py --limit 2          # 试采集
  python scripts/collect_hikrobot.py                    # 全量（当前列表共 743 + 124）
  python scripts/collect_hikrobot.py --workers 4        # 控制并发

输出：
  data/hikrobot/cameras/<model>/product.json
  data/hikrobot/cameras/<model>/images/*.png
  data/hikrobot/lenses/<model>/product.json
  data/hikrobot/lenses/<model>/images/*.png
  data/hikrobot/index.json
  data/hikrobot/collection_report.json
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any
from urllib.parse import urljoin
from urllib.request import Request, urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ROOT = os.path.join(ROOT, "data", "hikrobot")
BASE = "https://www.hikrobotics.com"
LIST_API = BASE + "/cn/Api/Foreground/Vision/VisionProductContent"
DETAIL_API = BASE + "/cn/Api/Foreground/Vision/VisionProductIntroduction?id={id}"
CONFIG_API = BASE + "/cn/Api/Foreground/Vision/VisionProductConfig?id={id}"
DOC_API = BASE + "/cn/Api/Foreground/Vision/VisionProductDocument?id={id}"

CATEGORIES = [
    {
        "key": "cameras",
        "label": "工业相机",
        "first": "27",
        "secondary": "259",
        "list_url": "https://www.hikrobotics.com/cn/machinevision/visionproduct/?typeId=27&id=259&pageNumber=1&pageSize=20&showEol=false",
    },
    {
        "key": "lenses",
        "label": "镜头",
        "first": "40",
        "secondary": "49",
        "list_url": "https://www.hikrobotics.com/cn/machinevision/visionproduct/?typeId=40&id=49&pageNumber=1&pageSize=20&showEol=false",
    },
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
}


def fetch_json(url: str, payload: dict[str, Any] | None = None, referer: str = "") -> dict[str, Any]:
    headers = dict(HEADERS)
    if referer:
        headers["Referer"] = referer
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    with urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_bytes(url: str, referer: str = "") -> bytes:
    headers = dict(HEADERS)
    headers.pop("Content-Type", None)
    if referer:
        headers["Referer"] = referer
    req = Request(url, headers=headers)
    with urlopen(req, timeout=60) as resp:
        return resp.read()


def safe_name(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value or "unknown")
    return value.rstrip(" .")[:160] or "unknown"


def absolute_url(url: str | None) -> str:
    if not url:
        return ""
    return urljoin(BASE + "/", url)


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    return html.unescape(re.sub(r"<[^>]+>", " ", value)).replace("\xa0", " ").strip()


def extract_image_urls(introduction_html: str | None) -> list[str]:
    if not introduction_html:
        return []
    return [absolute_url(x) for x in re.findall(r'<img[^>]+src=["\']([^"\']+)', introduction_html, flags=re.I)]


def list_products(category: dict[str, str], page_size: int = 500) -> tuple[list[dict[str, Any]], int]:
    records: list[dict[str, Any]] = []
    page = 1
    total = 0
    while True:
        payload = {
            "firstModuleId": category["first"],
            "page": page,
            "secondaryModuleId": category["secondary"],
            "size": page_size,
            "screening": [],
            "showEol": False,
        }
        data = fetch_json(LIST_API, payload, category["list_url"])
        content = (data.get("data") or {}).get("VisionProductContent") or {}
        batch = content.get("records") or []
        total = int(content.get("total") or total or 0)
        records.extend(batch)
        print(f"[list] {category['key']} page={page} got={len(batch)} total={total}", flush=True)
        if not batch or len(records) >= total or len(batch) < page_size:
            break
        page += 1
    return records, total


def image_suffix(url: str) -> str:
    path = url.split("?", 1)[0]
    suffix = os.path.splitext(path)[1].lower()
    return suffix if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp") else ".png"


def download_images(image_urls: list[tuple[str, str]], image_dir: str, referer: str) -> tuple[list[dict[str, Any]], list[str]]:
    """image_urls: [(view, url)]；返回 (manifest, errors)。"""
    os.makedirs(image_dir, exist_ok=True)
    manifest: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: dict[str, dict[str, Any]] = {}
    counter = 0
    for view, raw_url in image_urls:
        url = absolute_url(raw_url)
        if not url:
            continue
        if url in seen:
            if view not in seen[url]["views"]:
                seen[url]["views"].append(view)
            continue
        counter += 1
        filename = f"{view}.png" if view in ("front", "back") else f"content_{counter:02d}.png"
        filename = safe_name(filename)
        path = os.path.join(image_dir, filename)
        entry = {"views": [view], "sourceUrl": url, "path": os.path.relpath(path, ROOT).replace("\\", "/")}
        try:
            if not os.path.exists(path) or os.path.getsize(path) == 0:
                raw = fetch_bytes(url, referer)
                with open(path, "wb") as f:
                    f.write(raw)
            entry["bytes"] = os.path.getsize(path)
            seen[url] = entry
            manifest.append(entry)
        except Exception as exc:
            errors.append(f"{view}: {url} -> {type(exc).__name__}: {exc}")
    return manifest, errors


def collect_one(category: dict[str, str], record: dict[str, Any], out_root: str) -> dict[str, Any]:
    product_id = record.get("id")
    model = record.get("productModel") or f"product_{product_id}"
    folder_name = safe_name(model)
    model_dir = os.path.join(out_root, category["key"], folder_name)
    existing_json = os.path.join(model_dir, "product.json")
    if os.path.exists(existing_json):
        try:
            with open(existing_json, encoding="utf-8") as f:
                existing = json.load(f)
            if existing.get("productId") != product_id:
                folder_name = f"{folder_name}__{product_id}"
                model_dir = os.path.join(out_root, category["key"], folder_name)
        except Exception:
            pass
    image_dir = os.path.join(model_dir, "images")
    os.makedirs(model_dir, exist_ok=True)
    errors: list[str] = []
    detail = {}
    config_rows: list[dict[str, Any]] = []
    documents: list[dict[str, Any]] = []

    referer = f"{BASE}/cn/machinevision/productdetail/?id={product_id}"
    try:
        intro = fetch_json(DETAIL_API.format(id=product_id), referer=referer)
        detail = intro.get("data") or {}
    except Exception as exc:
        errors.append(f"detail: {type(exc).__name__}: {exc}")
        detail = record

    try:
        cfg = fetch_json(CONFIG_API.format(id=product_id), referer=referer)
        config_rows = cfg.get("data") or []
    except Exception as exc:
        errors.append(f"config: {type(exc).__name__}: {exc}")

    try:
        docs = fetch_json(DOC_API.format(id=product_id), referer=referer)
        documents = docs.get("data") or []
    except Exception as exc:
        errors.append(f"documents: {type(exc).__name__}: {exc}")

    images: list[tuple[str, str]] = []
    for view, key in (("front", "frontViewUrl"), ("back", "backViewUrl"), ("preview", "previewUrl")):
        if detail.get(key):
            images.append((view, detail[key]))
    for url in extract_image_urls(detail.get("productIntroduction")):
        images.append(("content", url))
    image_manifest, image_errors = download_images(images, image_dir, referer)
    errors.extend(image_errors)

    specs = []
    for row in config_rows:
        specs.append({
            "group": row.get("moduleName") or "",
            "name": row.get("name") or "",
            "value": row.get("value") if row.get("value") is not None else "",
        })

    product = {
        "brand": "Hikrobot",
        "category": category["key"],
        "categoryLabel": category["label"],
        "productId": product_id,
        "model": model,
        "folderName": folder_name,
        "productName": detail.get("productName") or record.get("productName") or "",
        "series": detail.get("secondModuleName") or "",
        "productTrends": detail.get("productTrends") or record.get("productTrends") or "",
        "materialCode": detail.get("materialCode") or record.get("materialCode") or "",
        "sourceListUrl": category["list_url"],
        "sourceDetailUrl": referer,
        "retrievedAt": datetime.now().isoformat(timespec="seconds"),
        "introductionText": strip_html(detail.get("productIntroduction")),
        "specs": specs,
        "images": image_manifest,
        "documents": [
            {
                "name": d.get("name") or "",
                "docName": d.get("docName") or "",
                "url": absolute_url(d.get("url")),
                "fileType": d.get("fileType") or "",
            }
            for d in documents
        ],
        "errors": errors,
    }
    with open(os.path.join(model_dir, "product.json"), "w", encoding="utf-8") as f:
        json.dump(product, f, ensure_ascii=False, indent=2)
    return product


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="每个类别只采前 N 个，0 表示全量")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--page-size", type=int, default=500)
    args = parser.parse_args()

    os.makedirs(OUT_ROOT, exist_ok=True)
    all_products: list[dict[str, Any]] = []
    report = {"generatedAt": datetime.now().isoformat(timespec="seconds"), "categories": []}
    for category in CATEGORIES:
        records, total = list_products(category, max(20, args.page_size))
        if args.limit:
            records = records[: args.limit]
        print(f"[collect] {category['key']} start {len(records)} / total {total}", flush=True)
        cat_products: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = {pool.submit(collect_one, category, rec, OUT_ROOT): rec for rec in records}
            done = 0
            for fut in as_completed(futures):
                rec = futures[fut]
                done += 1
                try:
                    product = fut.result()
                    cat_products.append(product)
                    print(f"[{done}/{len(records)}] {category['key']} {product['model']} "
                          f"specs={len(product['specs'])} images={len(product['images'])}", flush=True)
                except Exception as exc:
                    failures.append({"model": rec.get("productModel"), "id": rec.get("id"),
                                     "error": f"{type(exc).__name__}: {exc}"})
                    print(f"[{done}/{len(records)}] FAIL {rec.get('productModel')} {exc}", flush=True)
        cat_products.sort(key=lambda p: p["model"])
        all_products.extend(cat_products)
        report["categories"].append({
            "key": category["key"], "label": category["label"],
            "totalOnSite": total, "collected": len(cat_products), "failures": failures,
        })
        if failures:
            print(f"[warn] {category['key']} failures={len(failures)}", flush=True)

    index = {
        "brand": "Hikrobot",
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "root": "data/hikrobot",
        "categories": [
            {"key": c["key"], "label": c["label"], "total": c["totalOnSite"], "collected": c["collected"]}
            for c in report["categories"]
        ],
        "products": [
            {
                "category": p["category"],
                "model": p["model"],
                "modelSafe": p["folderName"],
                "productId": p["productId"],
                "productName": p["productName"],
                "series": p.get("series", ""),
                "productJson": f"{p['category']}/{p['folderName']}/product.json",
                "imageCount": len(p["images"]),
                "specCount": len(p["specs"]),
            }
            for p in all_products
        ],
    }
    with open(os.path.join(OUT_ROOT, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT_ROOT, "collection_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"[done] products={len(all_products)} index={os.path.join(OUT_ROOT, 'index.json')}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())