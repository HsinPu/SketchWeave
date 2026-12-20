"""墨線遮罩 → 骨架化 → 筆畫追蹤 → 簡化 / 平滑 / 重採樣 → 筆畫排序。

回傳的筆畫為 float32 (N,2) 陣列，座標系與輸入影像相同（x, y）。
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import cv2
import numpy as np

_N8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def ink_mask(bgr: np.ndarray, block: int = 15, c: int = 10) -> np.ndarray:
    """布林遮罩：True = 墨線像素（自適應閾值）。"""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    th = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                               cv2.THRESH_BINARY, block, c)
    return th < 128


def skeletonize(mask: np.ndarray, max_iter: int = 120) -> np.ndarray:
    """Zhang-Suen 細化（向量化），回傳單像素寬骨架。"""
    img = mask.astype(np.uint8)
    for _ in range(max_iter):
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            p2, p3, p4 = p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:]
            p5, p6, p7 = p[2:, 2:], p[2:, 1:-1], p[2:, :-2]
            p8, p9 = p[1:-1, :-2], p[:-2, :-2]
            b = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            a = ((p2 == 0) & (p3 == 1)).astype(np.uint8)
            a = a + ((p3 == 0) & (p4 == 1))
            a = a + ((p4 == 0) & (p5 == 1))
            a = a + ((p5 == 0) & (p6 == 1))
            a = a + ((p6 == 0) & (p7 == 1))
            a = a + ((p7 == 0) & (p8 == 1))
            a = a + ((p8 == 0) & (p9 == 1))
            a = a + ((p9 == 0) & (p2 == 1))
            cond = (img == 1) & (b >= 2) & (b <= 6) & (a == 1)
            if step == 0:
                cond &= (p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)
            else:
                cond &= (p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0)
            if cond.any():
                img[cond] = 0
                changed = True
        if not changed:
            break
    return img.astype(bool)


def neighbor_count(mask: np.ndarray) -> np.ndarray:
    k = np.ones((3, 3), np.float32)
    k[1, 1] = 0.0
    return cv2.filter2D(mask.astype(np.float32), -1, k,
                        borderType=cv2.BORDER_CONSTANT).astype(np.int16)


def trace_strokes(skel: np.ndarray, min_points: int = 5) -> list[np.ndarray]:
    """8 鄰接追蹤：先從端點（度數 1）出發，再處理剩下的迴圈。"""
    h, w = skel.shape
    deg = neighbor_count(skel)
    visited = np.zeros((h, w), dtype=bool)
    ys, xs = np.where(skel)

    def candidates(x: int, y: int):
        for dy, dx in _N8:
            yy, xx = y + dy, x + dx
            if 0 <= yy < h and 0 <= xx < w and skel[yy, xx] and not visited[yy, xx]:
                yield xx, yy

    def walk(sx: int, sy: int) -> list[tuple[int, int]]:
        pts = [(sx, sy)]
        visited[sy, sx] = True
        cur = (sx, sy)
        prev = None
        while True:
            cands = list(candidates(*cur))
            if not cands:
                break
            if prev is None or len(cands) == 1:
                nxt = cands[0]
            else:
                dx0, dy0 = cur[0] - prev[0], cur[1] - prev[1]
                nxt = max(cands, key=lambda c: (c[0] - cur[0]) * dx0 + (c[1] - cur[1]) * dy0)
            visited[nxt[1], nxt[0]] = True
            prev, cur = cur, nxt
            pts.append(cur)
        return pts

    starts = [(int(x), int(y)) for y, x in zip(ys, xs) if deg[y, x] == 1]
    starts.sort(key=lambda p: (p[1], p[0]))
    strokes: list[np.ndarray] = []
    for x, y in starts:
        if visited[y, x]:
            continue
        pts = walk(x, y)
        if len(pts) >= min_points:
            strokes.append(np.asarray(pts, dtype=np.float32))
    for x, y in zip(xs, ys):
        if not visited[y, x]:
            pts = walk(int(x), int(y))
            if len(pts) >= min_points:
                strokes.append(np.asarray(pts, dtype=np.float32))
    return strokes


def simplify_stroke(pts: np.ndarray, eps: float = 1.4) -> np.ndarray:
    if len(pts) < 3:
        return pts
    ap = cv2.approxPolyDP(pts.reshape(-1, 1, 2).astype(np.float32), eps, False)
    return ap.reshape(-1, 2)


def chaikin(pts: np.ndarray, iterations: int = 1) -> np.ndarray:
    """Chaikin 平滑（保留頭尾端點）。"""
    out = pts.astype(np.float32)
    for _ in range(iterations):
        if len(out) < 3:
            break
        q = 0.75 * out[:-1] + 0.25 * out[1:]
        r = 0.25 * out[:-1] + 0.75 * out[1:]
        mid = np.empty((len(q) * 2, 2), np.float32)
        mid[0::2] = q
        mid[1::2] = r
        out = np.vstack([out[:1], mid, out[-1:]])
    return out


def resample(pts: np.ndarray, spacing: float = 2.5) -> np.ndarray:
    """等距重採樣（保持順序）。"""
    if len(pts) < 2:
        return pts
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg)]).astype(np.float64)
    total = float(cum[-1])
    if total <= spacing:
        return pts[:2]
    n = int(max(2, round(total / spacing)))
    targets = np.linspace(0.0, total, n + 1)
    x = np.interp(targets, cum, pts[:, 0].astype(np.float64))
    y = np.interp(targets, cum, pts[:, 1].astype(np.float64))
    return np.stack([x, y], axis=1).astype(np.float32)


def stroke_length(pts: np.ndarray) -> float:
    if len(pts) < 2:
        return 0.0
    return float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())


def prepare_strokes(strokes: Iterable[np.ndarray], spacing: float = 2.5,
                    min_length: float = 6.0) -> list[np.ndarray]:
    """簡化 → Chaikin 平滑 → 等距重採樣；過短者丟棄。"""
    out: list[np.ndarray] = []
    for s in strokes:
        s = simplify_stroke(s)
        if len(s) < 2:
            continue
        s = chaikin(s, 1)
        s = resample(s, spacing)
        if stroke_length(s) >= min_length:
            out.append(s)
    return out


def order_strokes(strokes: Sequence[np.ndarray], start: tuple[float, float] | None = None,
                  max_dist: float | None = None) -> list[np.ndarray]:
    """貪婪最近端點排序（可反轉筆畫）。start 為首筆的起點參考（預設最左上端點）。"""
    remaining = list(strokes)
    out: list[np.ndarray] = []
    if not remaining:
        return out

    if start is None:
        best = None
        for i, s in enumerate(remaining):
            for j in (0, -1):
                p = s[j]
                key = (float(p[1]), float(p[0]))
                if best is None or key < best[0]:
                    best = (key, i, j)
        assert best is not None
        _, bi, bj = best
        s = remaining.pop(bi)
        if bj == -1:
            s = s[::-1].copy()
        out.append(s)
        cur = (float(s[-1][0]), float(s[-1][1]))
    else:
        cur = (float(start[0]), float(start[1]))

    while remaining:
        best_i, best_j, best_d = -1, 0, math.inf
        for i, s in enumerate(remaining):
            d0 = math.hypot(float(s[0][0]) - cur[0], float(s[0][1]) - cur[1])
            d1 = math.hypot(float(s[-1][0]) - cur[0], float(s[-1][1]) - cur[1])
            if d0 < best_d:
                best_d, best_i, best_j = d0, i, 0
            if d1 < best_d:
                best_d, best_i, best_j = d1, i, -1
        s = remaining.pop(best_i)
        if best_j == -1:
            s = s[::-1].copy()
        out.append(s)
        cur = (float(s[-1][0]), float(s[-1][1]))
    return out


def strokes_for_mask(strokes: Sequence[np.ndarray], allowed: np.ndarray,
                     min_overlap: int = 6) -> list[np.ndarray]:
    """挑出落在 allowed 內的筆畫（以重疊像素數判定）。"""
    h, w = allowed.shape
    out: list[np.ndarray] = []
    for s in strokes:
        xs = np.clip(np.round(s[:, 0]).astype(np.int32), 0, w - 1)
        ys = np.clip(np.round(s[:, 1]).astype(np.int32), 0, h - 1)
        if int(allowed[ys, xs].sum()) >= min_overlap:
            out.append(s)
    return out
