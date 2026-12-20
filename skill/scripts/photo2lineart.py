#!/usr/bin/env python3
"""照片 → 白板手繪稿（紙底 + 墨線 + 淡彩），給 SketchWeave 當插圖。

真實人物（公眾人物）用 AI 生圖常常「不像」；這支腳本把授權照片轉成手繪線稿：
  1. grabCut 去背（人物以外的背景直接變紙色）
  2. 雙邊濾波 → 自適應閾值 → 墨線（再把人物外輪廓描粗一點）
  3. k-means 平塗 + 淡彩（預設 45% 混紙色）
  4. 貼進紙底畫布（上方留 4%、下方留字幕帶），並輸出建議的元素框 JSON

用法：
  python photo2lineart.py 照片.jpg 手繪稿.png --size 9:16 --long-edge 1280 \
      [--fill 0.45] [--k 4] [--block 31] [--detail 9] [--outline 4] \
      [--paper #F5EBD7] [--band 0.16] [--no-cutout] [--crop x0,y0,x1,y1] \
      [--box-out 手繪稿.box.json]

授權提醒：用 Wikimedia Commons（CC BY 要署名／CC BY-SA 要署名＋相同方式分享）、
SpaceX 官方 Flickr（CC0）或公眾領域照片；不要用 Getty、Reuters 或新聞網站的照片。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_common import parse_size, imread_unicode, imwrite_unicode  # noqa: E402

INK_BGR = (46, 46, 46)


def _hex_to_bgr(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) != 6:
        raise ValueError("paper 要 #RRGGBB")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b, g, r)


def _largest_cc(mask: np.ndarray) -> np.ndarray:
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    if n <= 1:
        return mask.astype(bool)
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return lab == i


def _cutout(img: np.ndarray) -> np.ndarray:
    """grabCut 前景遮罩；失敗時退回中央 90% 的矩形。"""
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    rect = (int(w * 0.05), int(h * 0.02), int(w * 0.90), int(h * 0.96))
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(img, mask, rect, bgd, fgd, 6, cv2.GC_INIT_WITH_RECT)
        fg = (mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)
        if fg.mean() < 0.03:
            raise RuntimeError("grabCut 前景太小")
        fg = fg.astype(np.uint8)
        fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        fg = _largest_cc(fg).astype(np.uint8)
        fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
        return fg.astype(bool)
    except Exception:
        fg = np.zeros((h, w), bool)
        x0, y0, x1, y1 = int(w * 0.05), int(h * 0.02), int(w * 0.95), int(h * 0.98)
        fg[y0:y1, x0:x1] = True
        return fg


def photo_to_lineart(src: str, dst: str, size: str = "9:16", long_edge: int = 1280,
                     fill: float = 0.45, k: int = 4, block: int = 31, detail: int = 9,
                     outline: int = 4, paper: str = "#F5EBD7", band: float = 0.16,
                     cutout: bool = True, crop: str | None = None) -> dict:
    img = imread_unicode(src)
    if img is None:
        raise SystemExit(f"[err] 讀不到照片：{src}")
    ih, iw = img.shape[:2]
    W, H = parse_size(size, long_edge, iw, ih)

    if crop:
        x0, y0, x1, y1 = [int(v) for v in crop.split(",")]
        img = img[max(0, y0):y1, max(0, x0):x1]
        ih, iw = img.shape[:2]

    # 太大先縮（grabCut 很吃時間）
    if max(iw, ih) > 1600:
        s = 1600.0 / max(iw, ih)
        img = cv2.resize(img, (int(iw * s), int(ih * s)), interpolation=cv2.INTER_AREA)
        ih, iw = img.shape[:2]

    fg = _cutout(img) if cutout else np.ones((ih, iw), bool)
    ys, xs = np.where(fg)
    if len(xs) == 0:
        raise SystemExit("[err] 找不到人物（可加 --no-cutout 或 --crop）")
    bx0, bx1, by0, by1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    crop_img = img[by0:by1, bx0:bx1]
    fgc = fg[by0:by1, bx0:bx1]

    # 放進紙底畫布：上方留 4%、下方留字幕帶
    top_pad = 0.04 * H
    avail_h = H * (1.0 - band) - top_pad
    s = min(W * 0.96 / crop_img.shape[1], avail_h / crop_img.shape[0])
    nw, nh = max(2, int(crop_img.shape[1] * s)), max(2, int(crop_img.shape[0] * s))
    small = cv2.resize(crop_img, (nw, nh), interpolation=cv2.INTER_AREA)
    fgs = cv2.resize(fgc.astype(np.uint8), (nw, nh), interpolation=cv2.INTER_NEAREST).astype(bool)

    # 墨線：雙邊濾波 → 自適應閾值
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sm = cv2.bilateralFilter(gray, 9, 60, 60)
    sm = cv2.bilateralFilter(sm, 9, 45, 45)
    lines = cv2.adaptiveThreshold(sm, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                  cv2.THRESH_BINARY_INV, block, detail)
    lines = cv2.morphologyEx(lines, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    lines[~fgs] = 0
    if outline > 0:
        cnts, _ = cv2.findContours(fgs.astype(np.uint8), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(lines, cnts, -1, 255, outline)

    # 淡彩：k-means 平塗
    paper_bgr = np.array(_hex_to_bgr(paper), np.float32)
    canvas = np.full((H, W, 3), paper_bgr, np.uint8)
    ox, oy = (W - nw) // 2, int(round(top_pad))
    if fill > 0.01 and k >= 2:
        Z = small.reshape((-1, 3)).astype(np.float32)
        _, lab, cen = cv2.kmeans(Z, k, None,
                                 (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0),
                                 2, cv2.KMEANS_PP_CENTERS)
        fills = cen[lab.flatten()].reshape(small.shape).astype(np.uint8)
        fills = cv2.medianBlur(fills, 9)
        f = fills.astype(np.float32) * fill + paper_bgr * (1.0 - fill)
        f = cv2.GaussianBlur(f.astype(np.uint8), (0, 0), 2)
        region = canvas[oy:oy + nh, ox:ox + nw]
        region[fgs] = f[fgs]
    ln = canvas[oy:oy + nh, ox:ox + nw]
    m = lines > 0
    ln[m] = INK_BGR

    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    if not imwrite_unicode(dst, canvas):
        raise SystemExit(f"[err] 寫不出手繪稿：{dst}")
    box = {"schema": "sketch-whiteboard/photo-box/1",
           "canvas": {"width": W, "height": H},
           "box": {"x": int(ox), "y": int(oy), "width": int(nw), "height": int(nh)},
           "source": Path(src).name, "params": {"fill": fill, "k": k, "block": block,
                                                 "detail": detail, "outline": outline,
                                                 "paper": paper, "band": band}}
    return box


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="照片 → 白板手繪稿（紙底 + 墨線 + 淡彩）")
    p.add_argument("photo", help="來源照片（jpg/png）")
    p.add_argument("output", help="輸出的手繪稿 PNG")
    p.add_argument("--size", default="9:16", help="auto | 9:16 | 16:9 | 1:1 | WxH（預設 9:16）")
    p.add_argument("--long-edge", type=int, default=1280)
    p.add_argument("--fill", type=float, default=0.45, help="淡彩強度 0–1（0 = 只有線稿）")
    p.add_argument("--k", type=int, default=4, help="平塗色數（k-means，預設 4）")
    p.add_argument("--block", type=int, default=31, help="自適應閾值區塊（越大線越少，預設 31）")
    p.add_argument("--detail", type=int, default=9, help="自適應閾值 C（越小線越多，預設 9）")
    p.add_argument("--outline", type=int, default=4, help="人物外輪廓線寬 px（0 = 不描）")
    p.add_argument("--paper", default="#F5EBD7")
    p.add_argument("--band", type=float, default=0.16, help="底部留給字幕的比例（預設 0.16）")
    p.add_argument("--no-cutout", action="store_true", help="不去背（整張照片轉線稿）")
    p.add_argument("--crop", default=None, help="先裁切：x0,y0,x1,y1（原圖像素）")
    p.add_argument("--box-out", default=None, help="把建議的元素框寫成 JSON")
    args = p.parse_args(argv)

    box = photo_to_lineart(args.photo, args.output, size=args.size, long_edge=args.long_edge,
                           fill=args.fill, k=args.k, block=args.block, detail=args.detail,
                           outline=args.outline, paper=args.paper, band=args.band,
                           cutout=not args.no_cutout, crop=args.crop)
    if args.box_out:
        Path(args.box_out).write_text(json.dumps(box, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    print(f"[ok] 手繪稿：{args.output}")
    b = box["box"]
    print(f"[box] region {{'x': {b['x']}, 'y': {b['y']}, 'width': {b['width']}, "
          f"'height': {b['height']}}}  canvas {box['canvas']['width']}x{box['canvas']['height']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
