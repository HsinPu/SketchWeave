"""SketchWeave 渲染核心。

輸入：插圖（BGR）、標註 dict、RenderConfig、（可選）SRT cues
輸出：raw mp4（cv2 mp4v）→ H.264（ffmpeg / PyAV）＋可選音軌

流程：
  1. 紙張畫布 + 把插圖「contain」貼進舞台區（直式時下方留字幕帶）
  2. 墨線遮罩 → 骨架 → 筆畫排序（每個元素依 sequence/startMs 逐區作畫）
  3. 每區：允許遮罩 = region − 後續元素 region − protect
        ink 段（佔 duration 的 ink_ratio）：筆尖沿筆畫前進，逐一揭示原圖墨線
        color 段（其餘時間）：以「由墨線往外暈開」的距離場逐步上色（或由上而下擦）
  4. 全部畫完 → 顯示完整圖，停留 hold_ms
"""
from __future__ import annotations

import copy
import math
import shutil
from fractions import Fraction
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from wb_common import (PAPER_HEX, clamp, ease_in_out_sine, ease_out_cubic,
                       hex_to_bgr, make_paper, rect_xyxy, schedule_elements, scene_total_ms)
from wb_pen import PenOverlay, build_pen, build_pen_set
from wb_strokes import (ink_mask, order_strokes, prepare_strokes, skeletonize,
                        strokes_for_mask, trace_strokes)
from wb_subs import Cue, SubtitleTrack


@dataclass
class RenderConfig:
    out_w: int = 720
    out_h: int = 1280
    fps: int = 30
    paper: str = "auto"              # auto = 取樣插圖背景色；或 #RRGGBB
    grain: bool = True
    bg_tol: int = 22                 # 與背景色的差異容差（總和 |ΔB|+|ΔG|+|ΔR|）
    ink_ratio: float = 0.62
    ink_block: int | None = None      # None＝自動（墨線覆蓋 <4% 的柔邊圖自動用 21）
    ink_c: int | None = None          # None＝自動（柔邊圖用 6）
    fill_mode: str = "bloom"        # bloom | wipe
    pen: bool = True
    pen_scale: float = 0.85
    subs: bool = False
    sub_font: str | None = None
    sub_scale: float = 1.0
    sub_pos: str = "bottom"          # bottom | top
    margin: float = 0.03
    sub_band: float = 0.20
    trim: bool = True
    zoom: float = 1.0
    hold_ms: int = 650
    lead_ms: int = 0
    gap_ms: int = 120
    crf: int = 20
    total_ms: int | None = None
    sync_srt: bool = True
    camera: str = "focus"            # off | focus（每個元素鏡頭推近）
    camera_zoom_max: float = 1.45
    camera_ease_ms: int = 450        # 鏡頭移動的緩動時間
    camera_drift: float = 1.04       # 作畫期間的緩慢推近
    accents: bool = False            # 元素附帶的 highlight / underline / circle 收尾（預設關，--accents 開）
    ink_only: bool = False           # 只畫線稿、不上色（成片停在線稿）
    line_pause_ms: int = 0           # 每個元素「線稿畫完 → 上色前」停頓（猜謎／教學節奏）


def _norm_text(s: str) -> str:
    keep = []
    for ch in s or "":
        if ch.isalnum():
            keep.append(ch.lower())
    return "".join(keep)


def background_region(bgr: np.ndarray, bg_bgr: np.ndarray, tol: int = 22) -> np.ndarray:
    """背景＝「和 bg 相近」且「連到畫布邊界」的區域。

    只算邊界連通：封閉在輪廓裡面的淡色（臉、白色機身、奶油色紙片）不算背景，
    不然這些地方會被換成紙底 → 成片看起來褪色、輪廓變淺。
    """
    diff = np.abs(bgr.astype(np.int16) - bg_bgr.reshape(1, 1, 3)).sum(axis=2)
    near = (diff <= tol).astype(np.uint8)
    n, lab = cv2.connectedComponents(near, connectivity=4)
    if n <= 1:
        return np.zeros(diff.shape, bool)
    border = np.unique(np.concatenate([lab[0, :], lab[-1, :], lab[:, 0], lab[:, -1]]))
    border = border[border > 0]
    if border.size == 0:
        return np.zeros(diff.shape, bool)
    return np.isin(lab, border)


def sample_background(bgr: np.ndarray) -> np.ndarray:
    """插圖背景色＝「連到邊界、面積最大」的那塊顏色群的中位數。

    以前的四角取樣遇到紙偶／雲朵（四角是彩色紙片）會把背景判成彩色；
    改成候選色群各自做邊界連通、取面積最大的那塊，素紙底就抓得對。
    """
    h, w = bgr.shape[:2]
    s = 160.0 / max(h, w)
    sw, sh = max(4, int(round(w * s))), max(4, int(round(h * s)))
    small = cv2.resize(bgr, (sw, sh), interpolation=cv2.INTER_AREA)
    flat = small.reshape(-1, 3).astype(np.int32)
    q = flat // 16
    key = q[:, 0] * 1024 + q[:, 1] * 32 + q[:, 2]
    vals, counts = np.unique(key, return_counts=True)
    order = np.argsort(counts)[::-1][:6]
    best_area, best_cand = -1, None
    for i in order:
        cand = np.median(flat[key == vals[i]], axis=0).astype(np.int16)
        area = int(background_region(small, cand, 22).sum())
        if area > best_area:
            best_area, best_cand = area, cand
    if best_cand is None or best_area < 0.05 * flat.shape[0]:
        m = max(3, min(h, w) // 50)
        patches = [bgr[:m, :m], bgr[:m, -m:], bgr[-m:, :m], bgr[-m:, -m:]]
        px = np.concatenate([p.reshape(-1, 3) for p in patches], axis=0).astype(np.float32)
        return np.median(px, axis=0).astype(np.int16)
    region = background_region(small, best_cand, 22)
    px = small[region].astype(np.float32)
    return np.median(px, axis=0).astype(np.int16)


def artwork_mask(bgr: np.ndarray, bg_bgr: np.ndarray, tol: int = 22) -> np.ndarray:
    """非背景像素（線條 + 色塊）；只把連到邊界的 bg 近似色當背景。"""
    return ~background_region(bgr, bg_bgr, tol)


class Camera:
    """輸出畫面的虛擬鏡頭：以 (cx, cy) 為中心、z 倍縮放（z >= 1，不超出畫布）。"""

    def __init__(self, width: int, height: int):
        self.W, self.H = width, height
        self.cx, self.cy, self.z = width / 2.0, height / 2.0, 1.0

    def clamp(self, cx: float, cy: float, z: float) -> tuple[float, float, float]:
        z = max(1.0, float(z))
        hw, hh = self.W / (2.0 * z), self.H / (2.0 * z)
        cx = min(max(cx, hw), self.W - hw) if hw * 2.0 < self.W else self.W / 2.0
        cy = min(max(cy, hh), self.H - hh) if hh * 2.0 < self.H else self.H / 2.0
        return cx, cy, z

    def set(self, v: tuple[float, float, float]) -> None:
        self.cx, self.cy, self.z = self.clamp(*v)

    def view(self) -> tuple[float, float, float]:
        return (self.cx, self.cy, self.z)


class Renderer:
    def __init__(self, image_bgr: np.ndarray, ann: dict, cfg: RenderConfig,
                 cues: list[Cue] | None = None, log=print):
        self.log = log
        self.cfg = cfg
        self.ann = ann
        self.cues = cues or []
        self.W, self.H = int(cfg.out_w), int(cfg.out_h)
        ih, iw = image_bgr.shape[:2]
        self.img_w, self.img_h = iw, ih

        cv = ann.get("canvas") or {}
        cw = int(cv.get("width") or iw)
        ch = int(cv.get("height") or ih)
        self.ann_sx = iw / max(1, cw)
        self.ann_sy = ih / max(1, ch)

        # ── 裁掉插圖四周的空白紙邊（把主體放大、塞更滿）──
        if cfg.trim:
            bg0 = sample_background(image_bgr)
            art0 = artwork_mask(image_bgr, bg0, cfg.bg_tol)
            n_lab, lab, stats, _ = cv2.connectedComponentsWithStats(art0.astype(np.uint8), 8)
            if n_lab > 1:                     # 濾掉零星雜點，只留真的有東西的連通塊
                keep = np.zeros(n_lab, bool)
                keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= max(16, int(art0.size * 0.00006))
                art0 = keep[lab]
            ys0, xs0 = np.where(art0)
            if len(xs0):
                pad = int(round(0.015 * max(iw, ih)))
                cx0, cy0 = max(0, int(xs0.min()) - pad), max(0, int(ys0.min()) - pad)
                cx1, cy1 = min(iw, int(xs0.max()) + 1 + pad), min(ih, int(ys0.max()) + 1 + pad)
                if (cx1 - cx0) < iw or (cy1 - cy0) < ih:
                    ann = copy.deepcopy(ann)
                    ox, oy = cx0 / self.ann_sx, cy0 / self.ann_sy
                    for e in ann.get("elements", []):
                        r = e.get("region") or {}
                        if r:
                            r["x"] = int(round(r.get("x", 0) - ox))
                            r["y"] = int(round(r.get("y", 0) - oy))
                        for q in (e.get("protect") or []):
                            q["x"] = int(round(q["x"] - ox))
                            q["y"] = int(round(q["y"] - oy))
                    cvn = ann.setdefault("canvas", {})
                    cvn["width"] = int(round((cx1 - cx0) / self.ann_sx))
                    cvn["height"] = int(round((cy1 - cy0) / self.ann_sy))
                    image_bgr = image_bgr[cy0:cy1, cx0:cx1]
                    iw, ih = image_bgr.shape[1], image_bgr.shape[0]
                    self.ann = ann
                    self.ann_sx = iw / max(1, cvn["width"])
                    self.ann_sy = ih / max(1, cvn["height"])
                    self.img_w, self.img_h = iw, ih

        # ── 字幕（先建，才知道要留多少字幕帶）──
        self.track: SubtitleTrack | None = None
        if cfg.subs and self.cues:
            font_size = int(round(self.H / 34.0 * max(0.4, cfg.sub_scale)))
            self.track = SubtitleTrack(self.cues, self.W, self.H, font_size,
                                       font_path=cfg.sub_font, pos=cfg.sub_pos)

        # ── 排程 ──
        els = schedule_elements(ann, gap_ms=cfg.gap_ms, lead_ms=cfg.lead_ms,
                                hold_ms=cfg.hold_ms, total_ms=cfg.total_ms)
        if cfg.sync_srt and self.cues:
            self._sync_to_cues(els)
        els.sort(key=lambda e: (int(e["startMs"]), int(e.get("sequence") or 0)))
        self.elements = els
        declared = cfg.total_ms or ann.get("sceneDurationMs") or 0
        self.total_ms = scene_total_ms(els, hold_ms=cfg.hold_ms, declared=declared)
        if self.cues and cfg.sync_srt:
            # 自動對齊模式才把總長拉到字幕結尾；手動切點（--no-sync）時
            # 以宣告的 sceneDurationMs 為準，否則每幕多一兩幀、多幕累積會漂移
            self.total_ms = max(self.total_ms, self.cues[-1].end_ms + cfg.hold_ms)

        # ── 舞台（把原圖 contain 進可用區域）──
        top = cfg.margin * self.H
        if self.track is not None:               # 字幕帶 = 最高的字幕塊 + 底部間距 + 小緩衝
            band_h = 0
            for c in self.cues:
                band_h = max(band_h, int(self.track._bake(c.text)[0].shape[0]))
            bottom = float(min(0.42 * self.H, band_h + self.track.margin + 0.018 * self.H))
        elif cfg.subs:
            bottom = cfg.sub_band * self.H
        else:
            bottom = cfg.margin * self.H
        uw = self.W * (1.0 - 2.0 * cfg.margin)
        uh = self.H - top - bottom
        s = min(uw / iw, uh / ih)
        if cfg.zoom and cfg.zoom != 1.0:         # 額外放大（可吃一點邊，置中）
            s = min(s * max(0.3, cfg.zoom), self.W / iw, self.H / ih)
        sw, sh = max(2, int(round(iw * s))), max(2, int(round(ih * s)))
        self.scale = s
        self.x0 = int(round((self.W - sw) / 2.0))
        self.y0 = int(round(top + (uh - sh) / 2.0))
        self.stage = (self.x0, self.y0, sw, sh)

        interp = cv2.INTER_AREA if s < 1.0 else cv2.INTER_CUBIC
        resized = cv2.resize(image_bgr, (sw, sh), interpolation=interp)

        # 插圖背景色（四角取樣）→ 預設紙底色；只把「非背景」的畫面像素貼進成片
        self.bg_bgr = sample_background(resized)
        paper_hex = cfg.paper if cfg.paper and cfg.paper.lower() != "auto" else \
            "#%02X%02X%02X" % (int(self.bg_bgr[2]), int(self.bg_bgr[1]), int(self.bg_bgr[0]))
        self.paper = make_paper(self.W, self.H, paper_hex, grain=cfg.grain)
        self.paper_hex = paper_hex

        # 貼進畫布（舞台可超出畫布：只取可見交集，zoom 才不會爆）
        art_full = artwork_mask(resized, self.bg_bgr, cfg.bg_tol)
        # 墨線參數：沒指定就自動挑——用 15/10 量「墨線覆蓋率（占畫面內容）」，
        # <10% 表示柔邊圖（紙偶 3–8%；馬克筆／水墨 15–35%）→ 改用 21/6。
        # 手動給 --ink-block/--ink-c 就照給的。
        if cfg.ink_block is None or cfg.ink_c is None:
            # 用「原圖解析度」量（縮放後反鋸齒會讓覆蓋率變高，門檻不穩）
            _a0 = artwork_mask(image_bgr, sample_background(image_bgr))
            _cov = int((ink_mask(image_bgr) & _a0).sum()) / max(1, int(_a0.sum()))
            self.ink_block, self.ink_c = (21, 6) if _cov < 0.10 else (15, 10)
        else:
            self.ink_block, self.ink_c = int(cfg.ink_block), int(cfg.ink_c)
        ink_full = ink_mask(resized, block=self.ink_block, c=self.ink_c) & art_full
        self.art = np.zeros((self.H, self.W), bool)
        self.ink = np.zeros((self.H, self.W), bool)
        self.final = self.paper.copy()
        vx0, vy0 = max(0, self.x0), max(0, self.y0)
        vx1, vy1 = min(self.W, self.x0 + sw), min(self.H, self.y0 + sh)
        if vx1 > vx0 and vy1 > vy0:
            sx0, sy0 = vx0 - self.x0, vy0 - self.y0
            sx1, sy1 = sx0 + (vx1 - vx0), sy0 + (vy1 - vy0)
            a_vis = art_full[sy0:sy1, sx0:sx1]
            self.art[vy0:vy1, vx0:vx1] = a_vis
            self.ink[vy0:vy1, vx0:vx1] = ink_full[sy0:sy1, sx0:sx1]
            slot = self.final[vy0:vy1, vx0:vx1]
            slot[a_vis] = resized[sy0:sy1, sx0:sx1][a_vis]

        # ── 墨線、骨架、筆畫 ──
        # 線稿版最終畫面（只有墨線像素）
        self.final_ink = self.paper.copy()
        self.final_ink[self.ink] = self.final[self.ink]
        skel = skeletonize(self.ink)
        raw = trace_strokes(skel)
        self.strokes = prepare_strokes(raw, spacing=2.5, min_length=6.0)

        # 有機噪聲場（上色的邊緣擾動）
        rng = np.random.default_rng(7)
        n = rng.random((max(2, self.H // 14), max(2, self.W // 14))).astype(np.float32)
        n = cv2.resize(n, (self.W, self.H), interpolation=cv2.INTER_CUBIC)
        lo, hi = float(n.min()), float(n.max())
        self.noise = (n - lo) / max(1e-6, hi - lo)

        # 鉛筆（含多個傾斜角度）
        self.pen: PenOverlay | None = None
        self.pens: dict[int, PenOverlay] = {}
        if cfg.pen:
            pen_h = int(round(self.H * 0.27 * max(0.4, cfg.pen_scale)))
            for ang, (bgra, anchor) in build_pen_set(pen_h).items():
                self.pens[ang] = PenOverlay(bgra, anchor)
            self.pen = self.pens.get(0)

        # 鏡頭與作畫節奏狀態
        self.cam = Camera(self.W, self.H)
        self.zoom_mult = 1.0
        self._el_frames = 0
        self._el_total = 0
        self._cam_ease: dict | None = None
        self._accents: list[tuple[np.ndarray, np.ndarray, float]] = []

        # 執行期狀態
        self.canvas = self.paper.copy()
        self.revealed = np.zeros((self.H, self.W), bool)
        self.line_mask = np.zeros((self.H, self.W), np.uint8)
        self.cur_ms = 0.0
        self.writer: cv2.VideoWriter | None = None

    # ── SRT 對齊 ────────────────────────────────────────────────
    def _sync_to_cues(self, els: list[dict]) -> None:
        if not self.cues:
            return
        by_text = {}
        for c in self.cues:
            k = _norm_text(c.text)
            if k:
                by_text.setdefault(k, c)
        for e in els:
            sub = _norm_text(e.get("subtitle", ""))
            if len(sub) < 4:
                continue
            cue = by_text.get(sub)
            if cue is None:
                for k, c in by_text.items():
                    if len(k) >= 6 and (sub in k or k in sub):
                        cue = c
                        break
            if cue is None:
                continue
            start = max(0, cue.start_ms - 120)
            e["startMs"] = start
            e["durationMs"] = max(400, cue.end_ms - start)

    # ── 座標轉換 ────────────────────────────────────────────────
    def _to_canvas_rect(self, region: dict) -> tuple[int, int, int, int]:
        rx0, ry0, rx1, ry1 = rect_xyxy(region)
        sx = self.scale * self.ann_sx
        sy = self.scale * self.ann_sy
        return (int(round(self.x0 + rx0 * sx)), int(round(self.y0 + ry0 * sy)),
                int(round(self.x0 + rx1 * sx)), int(round(self.y0 + ry1 * sy)))

    def _allowed_mask(self, el: dict, later: list[dict]) -> np.ndarray:
        m = np.zeros((self.H, self.W), bool)
        x0, y0, x1, y1 = self._to_canvas_rect(el["region"])
        x0, x1 = int(clamp(x0, 0, self.W)), int(clamp(x1, 0, self.W))
        y0, y1 = int(clamp(y0, 0, self.H)), int(clamp(y1, 0, self.H))
        m[y0:y1, x0:x1] = True
        for l in later:
            lx0, ly0, lx1, ly1 = self._to_canvas_rect(l["region"])
            lx0, lx1 = int(clamp(lx0, 0, self.W)), int(clamp(lx1, 0, self.W))
            ly0, ly1 = int(clamp(ly0, 0, self.H)), int(clamp(ly1, 0, self.H))
            m[ly0:ly1, lx0:lx1] = False
        for pr in el.get("protect", []) or []:
            px0, py0, px1, py1 = self._to_canvas_rect(pr)
            px0, px1 = int(clamp(px0, 0, self.W)), int(clamp(px1, 0, self.W))
            py0, py1 = int(clamp(py0, 0, self.H)), int(clamp(py1, 0, self.H))
            m[py0:py1, px0:px1] = False
        return m

    # ── 寫幀 ────────────────────────────────────────────────────
    def _write(self, pen_xy: tuple[float, float] | None, tilt: int = 0,
               pen_opacity: float = 1.0) -> None:
        assert self.writer is not None
        if self._cam_ease is not None:
            e = self._cam_ease
            e["i"] += 1
            t = ease_in_out_sine(e["i"] / e["n"])
            self.cam.set((e["v0"][0] + (e["v1"][0] - e["v0"][0]) * t,
                          e["v0"][1] + (e["v1"][1] - e["v0"][1]) * t,
                          e["v0"][2] + (e["v1"][2] - e["v0"][2]) * t))
            if e["i"] >= e["n"]:
                self._cam_ease = None
        z = self.cam.z * self.zoom_mult
        cx, cy, _ = self.cam.clamp(self.cam.cx, self.cam.cy, z)
        zoomed = abs(z - 1.0) > 1e-4 or abs(cx - self.W / 2.0) > 0.5 or abs(cy - self.H / 2.0) > 0.5
        has_pen = pen_xy is not None and bool(self.pens)
        if zoomed:
            M = np.array([[z, 0.0, self.W / 2.0 - z * cx],
                          [0.0, z, self.H / 2.0 - z * cy]], np.float32)
            frame = cv2.warpAffine(self.canvas, M, (self.W, self.H),
                                   flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        elif self.track is not None or has_pen:
            frame = self.canvas.copy()
        else:
            frame = self.canvas
        if self.track is not None:
            self.track.paint(frame, int(round(self.cur_ms)))
        if has_pen:
            sx = self.W / 2.0 + (pen_xy[0] - cx) * z
            sy = self.H / 2.0 + (pen_xy[1] - cy) * z
            pen = self.pens.get(int(tilt)) or self.pen
            if pen is not None:
                pen.stamp(frame, sx, sy, opacity=pen_opacity)
        self.writer.write(frame)
        self.cur_ms += 1000.0 / self.cfg.fps

    def _start_cam_ease(self, target: tuple[float, float, float], frames: int) -> None:
        self._cam_ease = {"v0": self.cam.view(), "v1": target, "n": max(1, int(frames)), "i": 0}

    def _fill_static(self, until_ms: float,
                     cam_target: tuple[float, float, float] | None = None,
                     ease_first: bool = False) -> None:
        msf = 1000.0 / self.cfg.fps
        total = max(0, int(round((until_ms - self.cur_ms) / msf)))
        self.zoom_mult = 1.0
        if cam_target is not None and self.cfg.camera == "focus":
            ease_n = max(1, int(round(self.cfg.camera_ease_ms / msf)))
            if total >= ease_n:
                if ease_first:
                    self._start_cam_ease(cam_target, ease_n)
                    for _ in range(ease_n):
                        self._write(None)
                    for _ in range(total - ease_n):
                        self._write(None)
                else:
                    for _ in range(total - ease_n):
                        self._write(None)
                    self._start_cam_ease(cam_target, ease_n)
                    for _ in range(ease_n):
                        self._write(None)
            else:
                # 靜止時間不夠 → 緩動延續到元素開頭幾幀
                self._start_cam_ease(cam_target, ease_n)
                for _ in range(total):
                    self._write(None)
            return
        for _ in range(total):
            self._write(None)

    # ── 鏡頭 / 筆觸動態 ──────────────────────────────────────────
    def _view_for(self, el: dict) -> tuple[float, float, float]:
        """把某個元素的 region 框成鏡頭目標（推近到不超過 camera_zoom_max）。"""
        x0, y0, x1, y1 = self._to_canvas_rect(el["region"])
        x0, x1 = float(clamp(x0, 0, self.W)), float(clamp(x1, 0, self.W))
        y0, y1 = float(clamp(y0, 0, self.H)), float(clamp(y1, 0, self.H))
        w = max(16.0, x1 - x0)
        h = max(16.0, y1 - y0)
        pad = 0.16
        z = min(self.W / (w * (1.0 + 2.0 * pad)), self.H / (h * (1.0 + 2.0 * pad)))
        z = max(1.0, min(self.cfg.camera_zoom_max, z))
        return self.cam.clamp((x0 + x1) / 2.0, (y0 + y1) / 2.0, z)

    def _tick_zoom(self) -> None:
        if self._el_total > 0:
            self._el_frames = min(self._el_total, self._el_frames + 1)
            p = self._el_frames / float(self._el_total)
            self.zoom_mult = 1.0 + (self.cfg.camera_drift - 1.0) * p

    def _tilt_at(self, samples: list, cur: int) -> int:
        """依筆尖前進方向（右正左負）選一個鉛筆傾斜角。"""
        if cur <= 1 or not self.pens:
            return 0
        a = samples[max(0, cur - 4)]
        b = samples[cur]
        dx, dy = b[0] - a[0], b[1] - a[1]
        if abs(dx) < 1e-3 and abs(dy) < 1e-3:
            return 0
        k = dx / (abs(dx) + abs(dy))
        tilt = int(round(k * 2.0)) * 12
        tilt = max(-24, min(24, tilt))
        return tilt if tilt in self.pens else 0

    # ── 元素計畫 ────────────────────────────────────────────────
    def _build_plan(self, allowed: np.ndarray) -> dict:
        strokes = strokes_for_mask(self.strokes, allowed, min_overlap=6)
        if not strokes:
            return {"samples": [], "allowed": allowed}
        ys, xs = np.where(allowed)
        start = (float(xs.min()), float(ys.min())) if xs.size else None
        ordered = order_strokes(strokes, start=start)
        samples: list[tuple[float, float, bool]] = []
        for si, s in enumerate(ordered):
            n = len(s)
            for i in range(n):
                samples.append((float(s[i][0]), float(s[i][1]), si > 0 and i == 0))
        return {"samples": samples, "allowed": allowed}

    # ── 起筆段 ──────────────────────────────────────────────────
    def _apply_ink(self, allowed: np.ndarray) -> bool:
        newly = (self.line_mask > 0) & self.ink & allowed & ~self.revealed
        if not newly.any():
            return False
        self.canvas[newly] = self.final[newly]
        self.revealed |= newly
        return True

    def _draw_ink(self, plan: dict, frames: int, allowed: np.ndarray) -> None:
        samples = plan["samples"]
        n = len(samples)
        if n == 0:
            for _ in range(frames):
                self._write(None)
            return
        self.line_mask[:] = 0
        thick = max(3, int(round(self.H / 230.0)))
        cur = 0

        def seg(a, b):
            cv2.line(self.line_mask,
                     (int(round(a[0])), int(round(a[1]))),
                     (int(round(b[0])), int(round(b[1]))),
                     1, thickness=thick, lineType=cv2.LINE_8)

        seg(samples[0], samples[0])
        self._apply_ink(allowed)
        for f in range(frames):
            target = int(round((f + 1) * (n - 1) / max(1, frames)))
            while cur < target:
                a = samples[cur]
                b = samples[cur + 1]
                if not b[2]:          # b 是抬筆後的新起點 → 不畫連接線
                    seg(a, b)
                cur += 1
            self._apply_ink(allowed)
            self._tick_zoom()
            self._write((samples[cur][0], samples[cur][1]), tilt=self._tilt_at(samples, cur))

    # ── 上色段 ──────────────────────────────────────────────────
    def _draw_color(self, plan: dict, frames: int, allowed: np.ndarray) -> None:
        cfg = self.cfg
        zone = allowed & self.art
        ys, xs = np.where(zone)
        if ys.size == 0:
            for _ in range(frames):
                self._write(None)
            return
        ink_in = (self.ink & zone).astype(np.uint8)
        pen_xy: tuple[float, float] | None = None

        if cfg.fill_mode == "wipe":
            # 由上而下擦過去，邊緣帶有機起伏
            y0, y1 = int(ys.min()), int(ys.max())
            yy = np.arange(self.H, dtype=np.float32)[:, None]
            span = (y1 - y0 + 1) + 160.0
            for f in range(frames):
                p = ease_in_out_sine((f + 1) / frames)
                front = y0 - 80.0 + p * span
                mask = (yy <= front - (self.noise - 0.5) * 90.0) & zone & ~self.revealed
                if mask.any():
                    self.canvas[mask] = self.final[mask]
                    self.revealed |= mask
                    my, mx = np.where(mask)
                    tx, ty = float(mx.mean()), float(my.mean())
                    pen_xy = (tx, ty) if pen_xy is None else (
                        pen_xy[0] + (tx - pen_xy[0]) * 0.45,
                        pen_xy[1] + (ty - pen_xy[1]) * 0.45)
                self._tick_zoom()
                self._write(pen_xy)
        else:
            # bloom：由墨線往外暈開（距離場 + 噪聲）；沒有墨線時用噪聲場順序浮現
            if ink_in.any():
                dist = cv2.distanceTransform((1 - ink_in).astype(np.uint8), cv2.DIST_L2, 3).astype(np.float32)
                dn = dist * (0.78 + 0.44 * self.noise)
            else:
                dn = 0.05 + 0.9 * self.noise
            rmax = max(1e-3, float(dn[ys, xs].max()))
            # 進度用「已覆蓋面積比例」而不是半徑：半徑的 ease 尾巴會讓上色提早停住
            # （紙偶風這種大色塊特別明顯，最後 0.3–0.8 秒整個畫面不動）
            vals = dn[ys, xs]
            step = max(1, int(vals.size // 20000))
            srt = np.sort(vals[::step])
            for f in range(frames):
                # 起始就給 8% 面積（避免上色段一開頭 0.3 秒幾乎沒動）
                p = min(1.0, 0.08 + 0.92 * ease_in_out_sine((f + 1) / frames))
                j = min(srt.size - 1, int(p * (srt.size - 1)))
                r = float(srt[j]) if srt.size else rmax
                if f == frames - 1:
                    r = rmax + 1e-3
                mask = (dn <= r) & zone & ~self.revealed
                if mask.any():
                    self.canvas[mask] = self.final[mask]
                    self.revealed |= mask
                    my, mx = np.where(mask)
                    tx, ty = float(mx.mean()), float(my.mean())
                    pen_xy = (tx, ty) if pen_xy is None else (
                        pen_xy[0] + (tx - pen_xy[0]) * 0.45,
                        pen_xy[1] + (ty - pen_xy[1]) * 0.45)
                self._tick_zoom()
                self._write(pen_xy)

        rest = zone & ~self.revealed
        if rest.any():
            self.canvas[rest] = self.final[rest]
            self.revealed |= rest

    # ── 收尾點綴（highlight / underline / circle）─────────────────
    ACCENT_COLORS = {"highlight": "#FFD24A", "underline": "#E2574C", "circle": "#2563EB"}

    def _blend_mask(self, base: np.ndarray, mask: np.ndarray, bgr: np.ndarray,
                    alpha: float) -> None:
        a = (mask.astype(np.float32) * (alpha / 255.0))[..., None]
        f = base.astype(np.float32) * (1.0 - a) + bgr.reshape(1, 1, 3) * a
        self.canvas[:] = np.clip(f, 0, 255).astype(np.uint8)

    def _art_bbox(self, el: dict) -> tuple[int, int, int, int]:
        """元素 region 內「實際畫面像素」的邊界框（沒有畫面像素就退回 region）。"""
        x0, y0, x1, y1 = self._to_canvas_rect(el["region"])
        x0, x1 = int(clamp(x0, 0, self.W)), int(clamp(x1, 0, self.W))
        y0, y1 = int(clamp(y0, 0, self.H)), int(clamp(y1, 0, self.H))
        sub = self.art[y0:y1, x0:x1]
        ys, xs = np.where(sub)
        if xs.size == 0:
            return x0, y0, x1, y1
        return (x0 + int(xs.min()), y0 + int(ys.min()),
                x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1)

    def _draw_accent(self, el: dict, frames: int) -> None:
        kind = str(el.get("accent") or "").strip().lower()
        if kind not in self.ACCENT_COLORS or frames <= 0:
            return
        x0, y0, x1, y1 = self._art_bbox(el)
        if x1 - x0 < 10 or y1 - y0 < 10:
            return
        bgr = np.array(hex_to_bgr(el.get("accentColor") or self.ACCENT_COLORS[kind]),
                       dtype=np.float32)
        base = self.canvas.copy()
        mask = np.zeros((self.H, self.W), np.uint8)
        rng = np.random.default_rng(2024 + x0 + y0)
        thick = max(4, int(round(self.H / 110.0)))

        if kind == "highlight":
            yc = int((y0 + y1) / 2)
            half = int(max(8, min((y1 - y0) * 0.20, self.H * 0.045)))
            xa, xb = x0 + 2, x1 - 2
            prev = xa
            for f in range(frames):
                p = ease_in_out_sine((f + 1) / frames)
                xe = int(round(xa + (xb - xa) * p))
                cv2.line(mask, (prev, yc), (xe, yc), 255, thickness=half * 2, lineType=cv2.LINE_AA)
                cv2.circle(mask, (xe, yc), half, 255, -1, lineType=cv2.LINE_AA)
                prev = xe
                self._blend_mask(base, mask, bgr, 0.40)
                self._tick_zoom()
                self._write((float(xe), float(yc)))
            self._accents.append((mask.copy(), bgr, 0.40))
            return

        if kind == "underline":
            yb = float(min(self.H - 6, y1 + max(6, int((y1 - y0) * 0.045))))
            xs = np.linspace(x0, x1, 48)
            wob = np.cumsum(rng.normal(0.0, 0.8, len(xs)))
            wob -= wob.mean()
            ys = np.clip(yb + wob, 0, self.H - 2)
            pts = list(zip(xs, ys))
            prev = 0
            for f in range(frames):
                p = ease_in_out_sine((f + 1) / frames)
                k = int(round(p * (len(pts) - 1)))
                for i in range(prev, k):
                    cv2.line(mask, (int(pts[i][0]), int(pts[i][1])),
                             (int(pts[i + 1][0]), int(pts[i + 1][1])), 255,
                             thickness=thick, lineType=cv2.LINE_AA)
                prev = k
                self._blend_mask(base, mask, bgr, 0.92)
                self._tick_zoom()
                self._write((float(pts[k][0]), float(pts[k][1])))
            self._accents.append((mask.copy(), bgr, 0.92))
            return

        # circle：手繪圈，繞一圈再多 6%
        cx_, cy_ = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        rx, ry = (x1 - x0) * 0.58, (y1 - y0) * 0.58
        th = np.linspace(-0.5, 2.0 * math.pi * 1.06, 72)
        jit = 1.0 + 0.045 * np.sin(th * 3.0 + 1.3)
        pts = [(cx_ + rx * j * math.cos(t), cy_ + ry * j * math.sin(t) + 0.015 * ry * math.sin(t * 2.0))
               for t, j in zip(th, jit)]
        prev = 0
        for f in range(frames):
            p = ease_in_out_sine((f + 1) / frames)
            k = int(round(p * (len(pts) - 1)))
            for i in range(prev, k):
                cv2.line(mask, (int(pts[i][0]), int(pts[i][1])),
                         (int(pts[i + 1][0]), int(pts[i + 1][1])), 255,
                         thickness=max(4, thick - 2), lineType=cv2.LINE_AA)
            prev = k
            self._blend_mask(base, mask, bgr, 0.80)
            self._tick_zoom()
            self._write((float(pts[k][0]), float(pts[k][1])))
        self._accents.append((mask.copy(), bgr, 0.80))

    # ── 主流程 ──────────────────────────────────────────────────
    def render(self, raw_path: str | Path) -> dict:
        cfg = self.cfg
        raw_path = Path(raw_path)
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        self.writer = cv2.VideoWriter(str(raw_path), fourcc, float(cfg.fps), (self.W, self.H))
        if not self.writer.isOpened():
            raise RuntimeError("無法開啟影片寫入器")
        self.canvas = self.paper.copy()
        self.revealed[:] = False
        self.cur_ms = 0.0
        try:
            for idx, el in enumerate(self.elements):
                start = int(el["startMs"])
                dur = int(el["durationMs"])
                allowed = self._allowed_mask(el, self.elements[idx + 1:])
                target = self._view_for(el) if cfg.camera == "focus" else None
                self._fill_static(start, cam_target=target)
                plan = self._build_plan(allowed)
                total_frames = max(2, int(round(dur * cfg.fps / 1000.0)))
                accent_frames = 0
                if cfg.accents and el.get("accent") and not cfg.ink_only:
                    accent_frames = min(total_frames // 3, max(2, int(round(0.32 * cfg.fps))))
                pause_frames = 0
                if cfg.ink_only:
                    ink_frames = max(1, total_frames - accent_frames)
                    color_frames = 0
                elif plan.get("samples"):
                    if cfg.line_pause_ms > 0:
                        pause_frames = min(total_frames // 4,
                                           int(round(cfg.line_pause_ms * cfg.fps / 1000.0)))
                    ink_frames = max(1, min(total_frames - accent_frames - pause_frames - 1,
                                            int(round(dur * cfg.ink_ratio * cfg.fps / 1000.0))))
                    color_frames = max(1, total_frames - accent_frames - ink_frames - pause_frames)
                else:
                    ink_frames = 0          # 沒有墨線（純色塊）→ 直接進上色段
                    color_frames = max(1, total_frames - accent_frames)
                self._el_frames = 0
                self._el_total = ink_frames + pause_frames + color_frames + accent_frames
                self.zoom_mult = 1.0
                if ink_frames > 0:
                    self._draw_ink(plan, ink_frames, allowed)
                for _ in range(pause_frames):     # 線稿停頓（讓觀眾猜一下）
                    self._tick_zoom()
                    self._write(None)
                if color_frames > 0:
                    self._draw_color(plan, color_frames, allowed)
                if accent_frames:
                    self._draw_accent(el, accent_frames)
            self.canvas[:] = self.final_ink if cfg.ink_only else self.final
            for _m, _b, _al in self._accents:
                self._blend_mask(self.canvas, _m, _b, _al)
            self.zoom_mult = 1.0
            end_ms = max(float(self.total_ms), self.cur_ms + self.cfg.hold_ms)
            self._fill_static(end_ms, cam_target=(self.W / 2.0, self.H / 2.0, 1.0), ease_first=True)
        finally:
            self.writer.release()
            self.writer = None
        return {"frames_rendered": int(round(self.cur_ms * cfg.fps / 1000.0)),
                "duration_ms": int(round(self.cur_ms)),
                "elements": len(self.elements),
                "strokes": len(self.strokes)}


# ── 編碼 / 混音 / 長度 ─────────────────────────────────────────────


def media_duration_ms(path: str | Path) -> int | None:
    try:
        import av
        with av.open(str(path)) as c:
            if c.duration is not None:
                return int(round(c.duration / 1000.0))  # av.time_base = 1e6 → 微秒
    except Exception:
        pass
    ff = shutil.which("ffprobe")
    if ff:
        try:
            r = subprocess.run([ff, "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(path)], capture_output=True, text=True)
            if r.returncode == 0 and r.stdout.strip():
                return int(round(float(r.stdout.strip()) * 1000))
        except Exception:
            pass
    return None


def _encode_with_pyav(src: Path, dst: Path, audio: Path | None, log) -> Path:
    import av
    inp = av.open(str(src))
    out = av.open(str(dst), "w")
    try:
        in_v = inp.streams.video[0]
        out_v = out.add_stream("h264", rate=in_v.average_rate or 30)
        out_v.width, out_v.height = in_v.width, in_v.height
        out_v.pix_fmt = "yuv420p"
        try:
            out_v.codec_context.sample_aspect_ratio = Fraction(1, 1)   # 一定要寫比例，否則播放器可能當正方形
        except Exception:
            pass
        out_v.options = {"crf": "20", "preset": "medium"}
        for frame in inp.decode(video=0):
            frame.pts = None
            for pkt in out_v.encode(frame):
                out.mux(pkt)
        for pkt in out_v.encode():
            out.mux(pkt)

        if audio is not None:
            a_in = av.open(str(audio))
            in_a = a_in.streams.audio[0]
            out_a = out.add_stream("aac", rate=48000)
            out_a.bit_rate = 192000
            from av.audio.resampler import AudioResampler
            rs = AudioResampler(format="fltp", layout="stereo", rate=48000)
            for frame in a_in.decode(audio=0):
                for rf in rs.resample(frame):
                    rf.pts = None
                    for pkt in out_a.encode(rf):
                        out.mux(pkt)
            for pkt in out_a.encode():
                out.mux(pkt)
            a_in.close()
    finally:
        out.close()
        inp.close()
    return dst


def encode_h264(src: str | Path, dst: str | Path, crf: int = 20,
                audio: str | Path | None = None, log=print) -> Path:
    """raw mp4v → H.264（+可選 AAC 音軌）。優先用系統 ffmpeg，否則 PyAV。"""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    audio_p = Path(audio) if audio else None
    ff = shutil.which("ffmpeg")
    if ff:
        cmd = [ff, "-y", "-loglevel", "error", "-i", str(src)]
        if audio_p is not None:
            cmd += ["-i", str(audio_p)]
        cmd += ["-vf", "setsar=1", "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        if audio_p is not None:
            cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-shortest"]
        cmd += [str(dst)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            return dst
        log(f"[warn] ffmpeg 轉檔失敗，改用 PyAV: {(r.stderr or '').strip()[:300]}")
    return _encode_with_pyav(src, dst, audio_p, log)
