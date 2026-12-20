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

import math
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from wb_common import (PAPER_HEX, clamp, ease_in_out_sine, ease_out_cubic,
                       make_paper, rect_xyxy, schedule_elements, scene_total_ms)
from wb_pen import PenOverlay, build_pen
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
    fill_mode: str = "bloom"        # bloom | wipe
    pen: bool = True
    pen_scale: float = 1.0
    subs: bool = False
    sub_font: str | None = None
    sub_scale: float = 1.0
    sub_pos: str = "bottom"          # bottom | top
    margin: float = 0.045
    sub_band: float = 0.20
    hold_ms: int = 650
    lead_ms: int = 0
    gap_ms: int = 120
    crf: int = 20
    total_ms: int | None = None
    sync_srt: bool = True


def _norm_text(s: str) -> str:
    keep = []
    for ch in s or "":
        if ch.isalnum():
            keep.append(ch.lower())
    return "".join(keep)


def sample_background(bgr: np.ndarray) -> np.ndarray:
    """四角內縮取樣，回傳插圖背景色（BGR 中位數）。"""
    h, w = bgr.shape[:2]
    m = max(3, min(h, w) // 50)
    patches = [bgr[:m, :m], bgr[:m, -m:], bgr[-m:, :m], bgr[-m:, -m:]]
    px = np.concatenate([p.reshape(-1, 3) for p in patches], axis=0).astype(np.float32)
    return np.median(px, axis=0).astype(np.int16)


def artwork_mask(bgr: np.ndarray, bg_bgr: np.ndarray, tol: int = 22) -> np.ndarray:
    """非背景像素（線條 + 色塊），背景雜訊不包含在內。"""
    diff = np.abs(bgr.astype(np.int16) - bg_bgr.reshape(1, 1, 3)).sum(axis=2)
    return diff > tol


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

        # ── 排程 ──
        els = schedule_elements(ann, gap_ms=cfg.gap_ms, lead_ms=cfg.lead_ms,
                                hold_ms=cfg.hold_ms, total_ms=cfg.total_ms)
        if cfg.sync_srt and self.cues:
            self._sync_to_cues(els)
        els.sort(key=lambda e: (int(e["startMs"]), int(e.get("sequence") or 0)))
        self.elements = els
        declared = cfg.total_ms or ann.get("sceneDurationMs") or 0
        self.total_ms = scene_total_ms(els, hold_ms=cfg.hold_ms, declared=declared)
        if self.cues:
            self.total_ms = max(self.total_ms, self.cues[-1].end_ms + cfg.hold_ms)

        # ── 舞台（把原圖 contain 進可用區域）──
        top = cfg.margin * self.H
        bottom = (cfg.sub_band * self.H) if cfg.subs else cfg.margin * self.H
        uw = self.W * (1.0 - 2.0 * cfg.margin)
        uh = self.H - top - bottom
        s = min(uw / iw, uh / ih)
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

        art = artwork_mask(resized, self.bg_bgr, cfg.bg_tol)
        self.art = np.zeros((self.H, self.W), bool)
        self.art[self.y0:self.y0 + sh, self.x0:self.x0 + sw] = art
        self.final = self.paper.copy()
        slot = self.final[self.y0:self.y0 + sh, self.x0:self.x0 + sw]
        slot[art] = resized[art]

        # ── 墨線、骨架、筆畫 ──
        self.ink = np.zeros((self.H, self.W), bool)
        self.ink[self.y0:self.y0 + sh, self.x0:self.x0 + sw] = ink_mask(resized) & art
        skel = skeletonize(self.ink)
        raw = trace_strokes(skel)
        self.strokes = prepare_strokes(raw, spacing=2.5, min_length=6.0)

        # 有機噪聲場（上色的邊緣擾動）
        rng = np.random.default_rng(7)
        n = rng.random((max(2, self.H // 14), max(2, self.W // 14))).astype(np.float32)
        n = cv2.resize(n, (self.W, self.H), interpolation=cv2.INTER_CUBIC)
        lo, hi = float(n.min()), float(n.max())
        self.noise = (n - lo) / max(1e-6, hi - lo)

        # 字幕
        self.track: SubtitleTrack | None = None
        if cfg.subs and self.cues:
            font_size = int(round(self.H / 34.0 * max(0.4, cfg.sub_scale)))
            self.track = SubtitleTrack(self.cues, self.W, self.H, font_size,
                                       font_path=cfg.sub_font, pos=cfg.sub_pos)

        # 鉛筆
        self.pen: PenOverlay | None = None
        if cfg.pen:
            pen_h = int(round(self.H * 0.27 * max(0.4, cfg.pen_scale)))
            bgra, anchor = build_pen(pen_h)
            self.pen = PenOverlay(bgra, anchor)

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
    def _write(self, pen_xy: tuple[float, float] | None) -> None:
        assert self.writer is not None
        need_copy = self.track is not None or (self.pen is not None and pen_xy is not None)
        frame = self.canvas.copy() if need_copy else self.canvas
        if self.track is not None:
            self.track.paint(frame, int(round(self.cur_ms)))
        if self.pen is not None and pen_xy is not None:
            self.pen.stamp(frame, pen_xy[0], pen_xy[1])
        self.writer.write(frame)
        self.cur_ms += 1000.0 / self.cfg.fps

    def _fill_static(self, until_ms: float) -> None:
        msf = 1000.0 / self.cfg.fps
        n = int(round((until_ms - self.cur_ms) / msf))
        for _ in range(max(0, n)):
            self._write(None)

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
            self._write((samples[cur][0], samples[cur][1]))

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
                self._write(pen_xy)
        else:
            # bloom：由墨線往外暈開（距離場 + 噪聲）
            dist = cv2.distanceTransform((1 - ink_in).astype(np.uint8), cv2.DIST_L2, 3).astype(np.float32)
            dn = dist * (0.78 + 0.44 * self.noise)
            rmax = max(1.0, float(dn[ys, xs].max()))
            for f in range(frames):
                r = ease_in_out_sine((f + 1) / frames) * rmax
                mask = (dn <= r) & zone & ~self.revealed
                if mask.any():
                    self.canvas[mask] = self.final[mask]
                    self.revealed |= mask
                    my, mx = np.where(mask)
                    tx, ty = float(mx.mean()), float(my.mean())
                    pen_xy = (tx, ty) if pen_xy is None else (
                        pen_xy[0] + (tx - pen_xy[0]) * 0.45,
                        pen_xy[1] + (ty - pen_xy[1]) * 0.45)
                self._write(pen_xy)

        rest = zone & ~self.revealed
        if rest.any():
            self.canvas[rest] = self.final[rest]
            self.revealed |= rest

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
                self._fill_static(start)
                allowed = self._allowed_mask(el, self.elements[idx + 1:])
                plan = self._build_plan(allowed)
                ink_frames = max(1, int(round(dur * cfg.ink_ratio * cfg.fps / 1000.0)))
                color_frames = max(1, int(round(dur * (1.0 - cfg.ink_ratio) * cfg.fps / 1000.0)))
                self._draw_ink(plan, ink_frames, allowed)
                self._draw_color(plan, color_frames, allowed)
            self.canvas[:] = self.final
            end_ms = max(float(self.total_ms), self.cur_ms + self.cfg.hold_ms)
            self._fill_static(end_ms)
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
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        if audio_p is not None:
            cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-shortest"]
        cmd += [str(dst)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            return dst
        log(f"[warn] ffmpeg 轉檔失敗，改用 PyAV: {(r.stderr or '').strip()[:300]}")
    return _encode_with_pyav(src, dst, audio_p, log)
