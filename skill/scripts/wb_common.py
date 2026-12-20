"""SketchWeave 共用工具：數值、幾何、影像讀寫、紙張、標註 schema 與排程。

所有座標一律使用「原圖像素座標系」（原點左上、整數）。
標註檔 schema（sketch-whiteboard/1）：
{
  "schema": "sketch-whiteboard/1",
  "sceneId": "scene-01",
  "canvas": {"width": 1672, "height": 941},
  "sceneDurationMs": 8600,
  "elements": [
    {
      "id": "el-01", "label": "猴子山", "sequence": 1,
      "subtitle": "猴子山上，一隻小猴子坐在山頂。",
      "region": {"x": 20, "y": 120, "width": 540, "height": 780},
      "startMs": 200, "durationMs": 2600,
      "protect": [{"x": 400, "y": 300, "width": 120, "height": 90}]
    }
  ]
}
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np

PAPER_HEX = "#F5EBD7"
SCHEMA_VERSION = "sketch-whiteboard/1"

# ── 數值 ────────────────────────────────────────────────────────


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease_in_out_sine(t: float) -> float:
    t = clamp(t, 0.0, 1.0)
    return 0.5 - 0.5 * math.cos(math.pi * t)


def ease_out_cubic(t: float) -> float:
    t = clamp(t, 0.0, 1.0)
    return 1.0 - (1.0 - t) ** 3


# ── 顏色 / 影像 ─────────────────────────────────────────────────


def hex_to_bgr(hex_color: str) -> tuple[int, int, int]:
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"色碼格式錯誤: {hex_color!r}")
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return (b, g, r)


def imread_unicode(path: str | Path) -> np.ndarray | None:
    """讀圖（支援 Windows 中文路徑）。"""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite_unicode(path: str | Path, img: np.ndarray) -> bool:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix if path.suffix else ".png"
    ok, buf = cv2.imencode(ext, img)
    if not ok:
        return False
    buf.tofile(str(path))
    return True


# ── 幾何 ────────────────────────────────────────────────────────


def rect_xyxy(region: dict) -> tuple[int, int, int, int]:
    x = int(round(region["x"]))
    y = int(round(region["y"]))
    w = int(round(region["width"]))
    h = int(round(region["height"]))
    return x, y, x + w, y + h


def rect_dict(x0: int, y0: int, x1: int, y1: int) -> dict:
    return {"x": int(x0), "y": int(y0), "width": int(x1 - x0), "height": int(y1 - y0)}


def rect_area(r: dict) -> int:
    return int(r["width"]) * int(r["height"])


def rect_iou(a: dict, b: dict) -> float:
    ax0, ay0, ax1, ay1 = rect_xyxy(a)
    bx0, by0, bx1, by1 = rect_xyxy(b)
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    union = rect_area(a) + rect_area(b) - inter
    return inter / union if union > 0 else 0.0


def rect_union(a: dict, b: dict) -> dict:
    ax0, ay0, ax1, ay1 = rect_xyxy(a)
    bx0, by0, bx1, by1 = rect_xyxy(b)
    return rect_dict(min(ax0, bx0), min(ay0, by0), max(ax1, bx1), max(ay1, by1))


def rect_clip(r: dict, width: int, height: int) -> dict:
    x0, y0, x1, y1 = rect_xyxy(r)
    x0 = int(clamp(x0, 0, width))
    y0 = int(clamp(y0, 0, height))
    x1 = int(clamp(x1, 0, width))
    y1 = int(clamp(y1, 0, height))
    return rect_dict(x0, y0, x1, y1)


def rect_overlaps(a: dict, b: dict) -> bool:
    ax0, ay0, ax1, ay1 = rect_xyxy(a)
    bx0, by0, bx1, by1 = rect_xyxy(b)
    return min(ax1, bx1) > max(ax0, bx0) and min(ay1, by1) > max(ay0, by0)


# ── 紙張 ────────────────────────────────────────────────────────


def make_paper(width: int, height: int, hex_color: str = PAPER_HEX,
               grain: bool = True, seed: int = 11) -> np.ndarray:
    """暖米黃紙底（BGR uint8）：底色 + 細顆粒 + 大尺度斑紋 + 輕微暈影。"""
    base = np.empty((height, width, 3), np.uint8)
    base[:] = hex_to_bgr(hex_color)
    if not grain:
        return base
    rng = np.random.default_rng(seed)
    fine = rng.normal(0.0, 1.0, (height, width, 1)).astype(np.float32) * 1.5
    gw, gh = max(2, width // 48), max(2, height // 48)
    coarse = rng.normal(0.0, 1.0, (gh, gw)).astype(np.float32)
    coarse = cv2.resize(coarse, (width, height), interpolation=cv2.INTER_CUBIC) * 2.2
    f = base.astype(np.float32) + fine + coarse[..., None]

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dx = (xx - width / 2.0) / (width / 2.0)
    dy = (yy - height / 2.0) / (height / 2.0)
    vig = 1.0 - 0.05 * np.clip(dx * dx + dy * dy, 0.0, 1.8)
    f *= vig[..., None]
    return np.clip(f, 0, 255).astype(np.uint8)


# ── 輸出尺寸 ─────────────────────────────────────────────────────


def _even(v: int) -> int:
    return max(2, int(v) - (int(v) % 2))


def parse_size(spec: str, long_edge: int, img_w: int, img_h: int) -> tuple[int, int]:
    """解析 --size：'auto' | 'WxH' | '9:16' | '16:9' | '1:1' | '4:5' | '3:4'。"""
    spec = (spec or "auto").strip().lower()
    if spec == "auto":
        if img_w >= img_h:
            w = long_edge
            h = int(round(long_edge * img_h / img_w))
        else:
            h = long_edge
            w = int(round(long_edge * img_w / img_h))
        return _even(w), _even(h)
    if "x" in spec:
        a, b = spec.split("x", 1)
        return _even(int(a)), _even(int(b))
    if ":" in spec:
        a, b = spec.split(":", 1)
        rw, rh = float(a), float(b)
        if rw >= rh:
            w = long_edge
            h = int(round(long_edge * rh / rw))
        else:
            h = long_edge
            w = int(round(long_edge * rw / rh))
        return _even(w), _even(h)
    raise ValueError(f"無法解析 --size: {spec!r}")


# ── 標註檔 ──────────────────────────────────────────────────────


class AnnotationError(ValueError):
    pass


def load_annotation(path: str | Path) -> dict:
    p = Path(path)
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except OSError as e:
        raise AnnotationError(f"讀不到標註檔: {p} ({e})") from e
    except json.JSONDecodeError as e:
        raise AnnotationError(f"標註檔 JSON 解析失敗: {p} ({e})") from e


def save_annotation(ann: dict, path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(ann, f, ensure_ascii=False, indent=2)
        f.write("\n")


def validate_annotation(ann: dict, image_w: int | None = None,
                        image_h: int | None = None) -> list[str]:
    """回傳問題清單（空 list = 通過）。"""
    issues: list[str] = []
    if not isinstance(ann, dict):
        return ["標註必須是 JSON 物件"]
    els = ann.get("elements")
    if not isinstance(els, list) or not els:
        return ["elements 必須是非空陣列"]

    cw = ch = None
    canvas = ann.get("canvas")
    if isinstance(canvas, dict):
        try:
            cw, ch = int(canvas["width"]), int(canvas["height"])
        except (KeyError, TypeError, ValueError):
            issues.append("canvas.width / canvas.height 必須是整數")
    elif image_w and image_h:
        cw, ch = image_w, image_h
    if image_w and image_h and cw and ch and (cw != image_w or ch != image_h):
        issues.append(f"canvas {cw}x{ch} 與原圖 {image_w}x{image_h} 不一致")
    cw = cw or image_w
    ch = ch or image_h

    seen_ids: set[str] = set()
    seqs: list[int] = []
    for i, el in enumerate(els):
        tag = f"elements[{i}]"
        if not isinstance(el, dict):
            issues.append(f"{tag} 不是物件")
            continue
        for key in ("region", "startMs", "durationMs"):
            if key not in el:
                issues.append(f"{tag} 缺欄位 {key}")
        reg = el.get("region")
        if isinstance(reg, dict):
            try:
                x0, y0, x1, y1 = rect_xyxy(reg)
                if x1 <= x0 or y1 <= y0:
                    issues.append(f"{tag} region 寬高必須 > 0")
                if cw and ch and (x0 < 0 or y0 < 0 or x1 > cw or y1 > ch):
                    issues.append(f"{tag} region 超出畫布 ({cw}x{ch})")
                for k in ("x", "y", "width", "height"):
                    if not isinstance(reg.get(k, 0), int):
                        issues.append(f"{tag} region.{k} 必須是整數像素")
            except (KeyError, TypeError, ValueError):
                issues.append(f"{tag} region 欄位不完整")
        elif "region" in el:
            issues.append(f"{tag} region 必須是物件")

        for pr in el.get("protect", []) or []:
            if not isinstance(pr, dict):
                issues.append(f"{tag} protect 內的項目必須是 region 物件")

        try:
            d = int(el.get("durationMs", 0))
            if d <= 0:
                issues.append(f"{tag} durationMs 必須 > 0")
            if int(el.get("startMs", 0)) < 0:
                issues.append(f"{tag} startMs 不可為負")
        except (TypeError, ValueError):
            issues.append(f"{tag} startMs / durationMs 必須是整數")

        seq = el.get("sequence")
        if seq is not None:
            seqs.append(int(seq))
        eid = str(el.get("id", ""))
        if eid:
            if eid in seen_ids:
                issues.append(f"{tag} id 重複: {eid}")
            seen_ids.add(eid)

    if len(seqs) == len(els) and sorted(seqs) != list(range(1, len(els) + 1)):
        issues.append("sequence 必須是從 1 起連續的整數且不重複")
    return issues


def schedule_elements(ann: dict, gap_ms: int = 120, lead_ms: int = 0,
                      hold_ms: int = 650, total_ms: int | None = None) -> list[dict]:
    """回傳排序後、補齊 startMs/durationMs 的元素清單（新 dict，不改原物件）。

    - 全部元素都沒有 startMs（或皆為 0）→ 依 sequence 平均分配 total（頭尾留白）
    - 有明確 startMs → 沿用；缺的接在前一個之後
    """
    els = [dict(e) for e in ann.get("elements", [])]
    els.sort(key=lambda e: (int(e.get("sequence") or 0), int(e.get("startMs") or 0)))
    total = int(total_ms or ann.get("sceneDurationMs") or 0)
    explicit = any(int(e.get("startMs") or 0) > 0 for e in els)
    if not els:
        return []

    if not explicit:
        n = len(els)
        if total <= 0:
            total = lead_ms + n * 2200 + gap_ms * (n - 1) + hold_ms
        usable = max(600, total - lead_ms - hold_ms - gap_ms * (n - 1))
        share = max(500, usable // n)
        cursor = lead_ms
        for e in els:
            dur = int(e.get("durationMs") or share)
            e["startMs"] = cursor
            e["durationMs"] = dur
            cursor += dur + gap_ms
    else:
        cursor = lead_ms
        for e in els:
            s = int(e.get("startMs") or 0)
            if s <= 0:
                s = cursor
            e["startMs"] = s
            e["durationMs"] = int(e.get("durationMs") or 2000)
            cursor = max(cursor, s + e["durationMs"] + gap_ms)
    return els


def scene_total_ms(elements: Iterable[dict], hold_ms: int = 650,
                   declared: int | None = None) -> int:
    """場景總時長：宣告值、最後結束 + 停留，兩者取大。"""
    last = 0
    for e in elements:
        last = max(last, int(e.get("startMs", 0)) + int(e.get("durationMs", 0)))
    return int(max(declared or 0, last + hold_ms))
