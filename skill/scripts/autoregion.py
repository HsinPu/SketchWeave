#!/usr/bin/env python3
"""自動分區：把一張插圖的墨線自動切成元素框，產出可編輯的 annotation.json + 檢查圖。

用法：
  python autoregion.py <圖片> [--out ANN.json] [--preview 預覽.png]
      [--duration-ms 8000] [--max-elements 8] [--min-ink 120] [--pad 14] [--join-px N]

無 --out 時把 JSON 印到 stdout。順序只是「閱讀順序」的初稿（上→下、左→右），
語意順序請由 agent / 使用者用字幕與畫面調整。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from wb_common import (SCHEMA_VERSION, imread_unicode, rect_clip, rect_dict, rect_iou,
                       rect_xyxy, save_annotation, schedule_elements)
from wb_strokes import ink_mask


def _contains_ratio(a: dict, b: dict) -> float:
    """b 被 a 覆蓋的比例（以 b 面積為分母）。"""
    ax0, ay0, ax1, ay1 = rect_xyxy(a)
    bx0, by0, bx1, by1 = rect_xyxy(b)
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_b = max(1, (bx1 - bx0) * (by1 - by0))
    return inter / area_b


def _should_merge(a: dict, b: dict) -> bool:
    if rect_iou(a, b) > 0.18:
        return True
    if _contains_ratio(a, b) > 0.82 or _contains_ratio(b, a) > 0.82:
        return True
    return False


def _merge(a: dict, b: dict) -> dict:
    ax0, ay0, ax1, ay1 = rect_xyxy(a)
    bx0, by0, bx1, by1 = rect_xyxy(b)
    out = rect_dict(min(ax0, bx0), min(ay0, by0), max(ax1, bx1), max(ay1, by1))
    out["ink"] = int(a.get("ink", 0)) + int(b.get("ink", 0))
    return out


def _gap_between(a: dict, b: dict) -> float:
    ax0, ay0, ax1, ay1 = rect_xyxy(a)
    bx0, by0, bx1, by1 = rect_xyxy(b)
    dx = max(0, max(ax0, bx0) - min(ax1, bx1))
    dy = max(0, max(ay0, by0) - min(ay1, by1))
    return float((dx * dx + dy * dy) ** 0.5)


def auto_regions(image_bgr: np.ndarray, max_elements: int = 8, min_ink: int = 120,
                 pad: int = 14, cell: int | None = None, density: float = 0.08,
                 join_px: int | None = None) -> list[dict]:
    """回傳元素 region 清單（含 ink 統計，已依閱讀順序排序）。

    做法：把墨線換算成「每格墨線密度」，只留有墨的密格 → 3×3 閉合後做連通域，
    再取每個連通域內墨線的實際邊界框。細長的地平線/連接線密度低，不會把
    不同主體黏在一起。
    """
    h, w = image_bgr.shape[:2]
    ink = ink_mask(image_bgr)
    if not ink.any():
        raise ValueError("圖片中找不到墨線（太淡、或背景不是淺色紙底？）")
    c = int(cell) if cell else max(16, int(round(min(h, w) / 30.0)))
    gh, gw = int(np.ceil(h / c)), int(np.ceil(w / c))
    pad_h, pad_w = gh * c - h, gw * c - w
    ink_f = np.zeros((gh * c, gw * c), np.float32)
    ink_f[:h, :w] = ink.astype(np.float32)
    occ = ink_f.reshape(gh, c, gw, c).mean(axis=(1, 3))

    thr = float(density)
    active = (occ > thr).astype(np.uint8)
    # 墨線太稀疏 → 逐步降低門檻
    tries = 0
    while active.sum() == 0 and tries < 6:
        thr *= 0.6
        active = (occ > thr).astype(np.uint8)
        tries += 1
    if active.sum() == 0:
        raise ValueError("圖片中找不到足夠墨線（可調低 --density 或 --min-ink）")

    grown = cv2.dilate(active, np.ones((3, 3), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(grown, connectivity=8)

    boxes: list[dict] = []
    for lab in range(1, n):
        cell_mask = labels == lab
        ys_cells, xs_cells = np.where(cell_mask)
        y0, y1 = int(ys_cells.min()) * c, int((ys_cells.max() + 1) * c)
        x0, x1 = int(xs_cells.min()) * c, int((xs_cells.max() + 1) * c)
        y1, x1 = min(h, y1), min(w, x1)
        if y1 <= y0 or x1 <= x0:
            continue
        ink_sub = ink[y0:y1, x0:x1]
        cnt = int(ink_sub.sum())
        if cnt < min_ink:
            continue
        rows = np.where(ink_sub.any(axis=1))[0]
        cols = np.where(ink_sub.any(axis=0))[0]
        if rows.size == 0:
            continue
        b = rect_dict(x0 + int(cols[0]), y0 + int(rows[0]),
                      x0 + int(cols[-1]) + 1, y0 + int(rows[-1]) + 1)
        b["ink"] = cnt
        boxes.append(b)
    if not boxes:
        raise ValueError("沒有足夠墨線的區塊（可調低 --min-ink / --density）")
    boxes.sort(key=lambda b: -b["ink"])
    boxes = boxes[: max(24, max_elements * 4)]

    # 合併重疊 / 包含
    changed = True
    while changed:
        changed = False
        used = [False] * len(boxes)
        merged: list[dict] = []
        for i in range(len(boxes)):
            if used[i]:
                continue
            cur = dict(boxes[i])
            used[i] = True
            for j in range(i + 1, len(boxes)):
                if used[j]:
                    continue
                if _should_merge(cur, boxes[j]):
                    cur = _merge(cur, boxes[j])
                    used[j] = True
                    changed = True
            merged.append(cur)
        boxes = merged

    # 太多 → 把最小的併進最近的
    while len(boxes) > max_elements:
        boxes.sort(key=lambda b: b["ink"])
        small = boxes.pop(0)
        best_i, best_d = 0, float("inf")
        for i, b in enumerate(boxes):
            d = _gap_between(small, b)
            if d < best_d:
                best_d, best_i = d, i
        boxes[best_i] = _merge(boxes[best_i], small)

    #  padding + clip
    out: list[dict] = []
    for b in boxes:
        x0, y0, x1, y1 = rect_xyxy(b)
        clipped = rect_clip(rect_dict(x0 - pad, y0 - pad, x1 + pad, y1 + pad), w, h)
        clipped["ink"] = b.get("ink", 0)
        if clipped["width"] >= 8 and clipped["height"] >= 8:
            out.append(clipped)

    # 閱讀順序：切成 3 條水平帶，再由左到右
    band_h = max(1, h // 3)
    out.sort(key=lambda r: (int((r["y"] + r["height"] / 2) // band_h),
                            int(r["x"]), int(r["y"])))
    return out


def build_annotation(image_bgr: np.ndarray, regions: list[dict], duration_ms: int = 8000) -> dict:
    h, w = image_bgr.shape[:2]
    elements = []
    for i, r in enumerate(regions, 1):
        elements.append({
            "id": f"el-{i:02d}",
            "label": f"元素 {i}",
            "sequence": i,
            "subtitle": "",
            "region": {"x": int(r["x"]), "y": int(r["y"]),
                       "width": int(r["width"]), "height": int(r["height"])},
            "startMs": 0,
            "durationMs": 0,
            "protect": [],
        })
    ann = {
        "schema": SCHEMA_VERSION,
        "sceneId": "scene-01",
        "canvas": {"width": int(w), "height": int(h)},
        "sceneDurationMs": int(duration_ms),
        "elements": elements,
    }
    els = schedule_elements(ann, total_ms=duration_ms, hold_ms=600, gap_ms=100, lead_ms=150)
    ann["elements"] = els
    return ann


def render_check_image(image_bgr: np.ndarray, ann: dict) -> np.ndarray:
    """在原圖上畫出編號框，檢查分區用。"""
    from PIL import Image, ImageDraw
    from wb_subs import load_font
    out = image_bgr.copy()
    h, w = out.shape[:2]
    pil = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB)).convert("RGBA")
    overlay = Image.new("RGBA", pil.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    font = load_font(max(14, w // 44))
    colors = [(220, 60, 50), (40, 130, 220), (230, 150, 30), (40, 160, 90),
              (160, 80, 200), (200, 90, 130), (90, 90, 90), (0, 150, 160)]
    for i, el in enumerate(ann["elements"]):
        r = el["region"]
        x0, y0, x1, y1 = rect_xyxy(r)
        c = colors[i % len(colors)]
        d.rectangle([x0, y0, x1, y1], outline=c + (255,), width=3)
        label = f"{i + 1}. {el.get('label') or el.get('id')}"
        tw = d.textlength(label, font=font)
        th = font.size + 8
        ly0 = max(0, y0 - th)
        d.rectangle([x0, ly0, x0 + tw + 12, ly0 + th], fill=c + (235,))
        d.text((x0 + 6, ly0 + 2), label, font=font, fill=(255, 255, 255, 255))
    comp = Image.alpha_composite(pil, overlay).convert("RGB")
    return cv2.cvtColor(np.asarray(comp), cv2.COLOR_RGB2BGR)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="SketchWeave 自動分區")
    p.add_argument("image")
    p.add_argument("--out", default=None, help="輸出 annotation.json")
    p.add_argument("--preview", default=None, help="輸出編號檢查圖 PNG")
    p.add_argument("--duration-ms", type=int, default=8000)
    p.add_argument("--max-elements", type=int, default=8)
    p.add_argument("--min-ink", type=int, default=120)
    p.add_argument("--pad", type=int, default=14)
    p.add_argument("--cell", type=int, default=None, help="密度網格大小（預設 min(w,h)/30）")
    p.add_argument("--density", type=float, default=0.08, help="每格墨線密度門檻（預設 0.08）")
    args = p.parse_args(argv)

    img = imread_unicode(args.image)
    if img is None:
        print(f"[err] 無法讀取圖片: {args.image}")
        return 1
    try:
        regions = auto_regions(img, max_elements=args.max_elements, min_ink=args.min_ink,
                               pad=args.pad, cell=args.cell, density=args.density)
    except ValueError as e:
        print(f"[err] {e}")
        return 1
    ann = build_annotation(img, regions, duration_ms=args.duration_ms)

    if args.out:
        save_annotation(ann, args.out)
        print(f"[ok] 寫出 {args.out}（{len(ann['elements'])} 個元素）")
    if args.preview:
        prev = render_check_image(img, ann)
        from wb_common import imwrite_unicode
        imwrite_unicode(args.preview, prev)
        print(f"[ok] 寫出 {args.preview}")
    if not args.out:
        print(json.dumps(ann, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
