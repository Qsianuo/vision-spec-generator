"""PDF 产品图纸 → 2D 产品轮廓候选。

用途：给 /lab 的“上传任意 PDF 自动生成 3D”提供几何数据。
做法：
  1. PyMuPDF 将每页渲染成高分辨率位图；
  2. OpenCV 对黑色线稿做阈值、膨胀、连通域分析；
  3. 丢弃页面边框、表格、图签和过小的文字块；
  4. 对候选区域做闭运算并填充外轮廓，返回归一化轮廓点；
  5. 按“面积 + 宽高比接近产品视图”评分，默认选中最高分候选。

依赖是可选导入：没有 pymupdf/opencv 时返回可读错误，不影响主项目零依赖运行。
"""
from __future__ import annotations

import base64
from typing import Any



def _load_cv():
    try:
        import cv2  # type: ignore
    except Exception as exc:  # pragma: no cover - 现场缺包路径
        raise RuntimeError("PDF 3D 导入需要 opencv-python，请先安装：pip install opencv-python") from exc
    return cv2


def _load_fitz():
    try:
        import fitz  # type: ignore
    except Exception as exc:  # pragma: no cover - 现场缺包路径
        raise RuntimeError("PDF 3D 导入需要 pymupdf，请先安装：pip install pymupdf") from exc
    return fitz


def _encode_png(cv2, image) -> str:
    ok, buf = cv2.imencode(".png", image)
    if not ok:
        return ""
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def _page_candidates(gray, page_index: int, page_w: int, page_h: int) -> list[dict[str, Any]]:
    cv2 = _load_cv()
    height, width = gray.shape[:2]
    inv = cv2.threshold(gray, 220, 255, cv2.THRESH_BINARY_INV)[1]
    margin = max(12, int(min(width, height) * 0.015))
    inv[:margin, :] = 0
    inv[-margin:, :] = 0
    inv[:, :margin] = 0
    inv[:, -margin:] = 0

    dilated = cv2.dilate(inv, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=1)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(dilated, 8)
    candidates: list[dict[str, Any]] = []
    for i in range(1, count):
        x, y, w, h, area = [int(v) for v in stats[i]]
        if w * h < 8000:
            continue
        if w > width * 0.82 and h > height * 0.82:
            continue
        if x <= margin or y <= margin or x + w >= width - margin or y + h >= height - margin:
            continue
        aspect = w / max(h, 1)
        if aspect < 0.22 or aspect > 4.5:
            continue
        pad = max(6, int(max(w, h) * 0.03))
        x0, y0 = max(0, x - pad), max(0, y - pad)
        x1, y1 = min(width, x + w + pad), min(height, y + h + pad)
        crop = gray[y0:y1, x0:x1]
        if crop.size == 0:
            continue
        dark = cv2.threshold(crop, 220, 255, cv2.THRESH_BINARY_INV)[1]
        closed = cv2.morphologyEx(
            dark, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
        )
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        contour = max(contours, key=cv2.contourArea)
        contour_area = float(cv2.contourArea(contour))
        if contour_area < 500:
            continue
        bx, by, bw, bh = cv2.boundingRect(contour)
        if bw < 50 or bh < 50:
            continue
        approx = cv2.approxPolyDP(contour, max(1.0, cv2.arcLength(contour, True) * 0.002), True)
        if len(approx) < 4:
            continue
        points = []
        for point in approx.reshape(-1, 2):
            px = (float(point[0]) + x0) / max(width, 1)
            py = (float(point[1]) + y0) / max(height, 1)
            points.append([round(px, 6), round(py, 6)])
        aspect = w / max(h, 1)
        fill = contour_area / max(1.0, float(bw * bh))
        aspect_fit = max(0.0, 1.0 - abs(aspect - 0.75) / 0.75)
        score = (w * h) * (0.25 + 0.75 * aspect_fit) * (0.55 + 0.45 * min(fill, 1.0))
        candidates.append({
            "page": page_index,
            "pageWidth": page_w,
            "pageHeight": page_h,
            "bbox": {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0},
            "contour": points,
            "score": round(float(score), 2),
            "aspect": round(float(aspect), 3),
            "fillRatio": round(float(fill), 3),
            "preview": _encode_png(cv2, crop),
        })
    return candidates


def analyze_pdf_product(pdf_bytes: bytes, max_pages: int = 6) -> dict[str, Any]:
    """PDF → 候选轮廓列表。

    返回结构：
      {ok, pageCount, selected, candidates: [{page, bbox, contour, score, preview, ...}]}
    """
    fitz = _load_fitz()
    cv2 = _load_cv()
    try:
        import numpy as np  # 延迟导入，保证没有 PDF 依赖时主服务仍可启动
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("PDF 3D 导入需要 numpy，请先安装：pip install numpy") from exc
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        return {"ok": False, "error": f"PDF 打开失败：{exc}"}

    candidates: list[dict[str, Any]] = []
    try:
        page_count = min(doc.page_count, max(1, int(max_pages)))
        for page_index in range(page_count):
            page = doc[page_index]
            pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8)
            if pix.n == 3:
                arr = arr.reshape(pix.height, pix.width, 3)
                gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
            else:
                arr = arr.reshape(pix.height, pix.width, pix.n)
                gray = cv2.cvtColor(arr, cv2.COLOR_RGBA2GRAY) if pix.n == 4 else arr[:, :, 0]
            candidates.extend(_page_candidates(gray, page_index, page.rect.width, page.rect.height))
    finally:
        doc.close()

    if not candidates:
        return {"ok": False, "error": "未从 PDF 中检测到可用的产品轮廓，请确认图纸包含闭合外形线"}
    candidates.sort(key=lambda c: c["score"], reverse=True)
    return {
        "ok": True,
        "pageCount": page_count,
        "selected": candidates[0],
        "candidates": candidates[:10],
    }