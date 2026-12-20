"""SRT 解析與字幕條繪製（繁中優先、無底色白字描邊）。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

_TIME_RE = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})")

FONT_CANDIDATES = [
    "C:/Windows/Fonts/msjhbd.ttc",       # 微軟正黑體 Bold
    "C:/Windows/Fonts/msjh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
]


@dataclass
class Cue:
    index: int
    start_ms: int
    end_ms: int
    text: str

    @property
    def dur_ms(self) -> int:
        return max(0, self.end_ms - self.start_ms)


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (0x3040 <= o <= 0x30FF) or (0x3400 <= o <= 0x9FFF) or (0xF900 <= o <= 0xFAFF) \
        or (0xFF00 <= o <= 0xFFEF) or (0xAC00 <= o <= 0xD7AF)


def _join_lines(lines: list[str]) -> str:
    out = ""
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        if out:
            a, b = out[-1], ln[0]
            if a.isascii() and b.isascii() and (a.isalnum() or a in ",.!?;:") and b.isalnum():
                out += " "
            elif a.isascii() and b.isascii() and a == " ":
                pass
        out += ln
    return out


def _to_ms(h: str, m: str, s: str, ms: str) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms.ljust(3, "0"))


def parse_srt(text: str) -> list[Cue]:
    """容忍 BOM、CRLF、多餘空行、逗號或點毫秒。"""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", text.strip())
    cues: list[Cue] = []
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        t_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if t_idx is None:
            continue
        times = _TIME_RE.findall(lines[t_idx])
        if len(times) < 2:
            continue
        start = _to_ms(*times[0])
        end = _to_ms(*times[1])
        body = _join_lines(lines[t_idx + 1:])
        if not body:
            continue
        cues.append(Cue(index=len(cues) + 1, start_ms=start, end_ms=end, text=body))
    return cues


def load_srt(path: str | Path) -> list[Cue]:
    return parse_srt(Path(path).read_text(encoding="utf-8-sig", errors="replace"))


def load_font(size: int, font_path: str | None = None) -> ImageFont.FreeTypeFont:
    cands = [font_path] if font_path else FONT_CANDIDATES
    for p in cands:
        if p and Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """CJK 逐字換行；英文儘量在空白處斷。回傳所有行（不截斷）。"""
    lines: list[str] = []
    for para in text.replace("\r", "").split("\n"):
        para = para.strip()
        if not para:
            continue
        cur = ""
        for ch in para:
            if font.getlength(cur + ch) <= max_w:
                cur += ch
                continue
            if ch.isascii() and (ch.isalnum()) and " " in cur:
                head, _, tail = cur.rpartition(" ")
                lines.append(head.rstrip())
                cur = tail + ch
            else:
                lines.append(cur.rstrip())
                cur = "" if ch == " " else ch
        if cur.strip():
            lines.append(cur.rstrip())
    return [ln for ln in lines if ln.strip()]


def render_strip(lines: list[str], width: int, font: ImageFont.FreeTypeFont,
                 fill: tuple[int, int, int] = (255, 255, 255),
                 stroke: tuple[int, int, int] = (30, 30, 34),
                 stroke_w: int = 4,
                 line_gap: float = 0.14) -> tuple[np.ndarray, np.ndarray]:
    """把字幕行畫成一條透明底影像。回傳 (bgr float32, alpha float32 HxWx1)。"""
    if not lines:
        return np.zeros((1, 1, 3), np.float32), np.zeros((1, 1, 1), np.float32)
    asc, desc = font.getmetrics()
    lh = int(round((asc + desc) * (1.0 + line_gap)))
    h = lh * len(lines) + stroke_w * 2 + 10
    im = Image.new("RGBA", (width, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, ln in enumerate(lines):
        tw = d.textlength(ln, font=font)
        x = (width - tw) / 2.0
        y = stroke_w + 4 + i * lh
        d.text((x, y), ln, font=font, fill=fill + (255,), stroke_width=stroke_w,
               stroke_fill=stroke + (255,))
    arr = np.asarray(im).astype(np.float32)
    bgr = arr[:, :, [2, 1, 0]].copy()
    alpha = arr[:, :, 3:4] / 255.0
    return bgr, alpha


class SubtitleTrack:
    """依時間取得字幕並疊到畫面上（快取每句的圖層）。"""

    def __init__(self, cues: list[Cue], width: int, canvas_h: int,
                 font_size: int, font_path: str | None = None,
                 pos: str = "bottom", margin_ratio: float = 0.065,
                 max_lines: int = 2, stroke_w: int | None = None):
        self.cues = sorted(cues, key=lambda c: c.start_ms)
        self.width = width
        self.canvas_h = canvas_h
        self.pos = pos
        self.margin = int(round(canvas_h * margin_ratio))
        self.max_lines = max_lines
        self.font_path = font_path
        self.font_size = font_size
        self.stroke_w = stroke_w if stroke_w is not None else max(2, round(canvas_h / 300))
        self._cache: dict[str, tuple[np.ndarray, np.ndarray, int]] = {}
        self._i = 0
        self._last_t = -1

    def _bake(self, text: str) -> tuple[np.ndarray, np.ndarray, int]:
        if text in self._cache:
            return self._cache[text]
        size = self.font_size
        lines: list[str] = []
        font = load_font(size, self.font_path)
        for _ in range(5):
            font = load_font(size, self.font_path)
            lines = wrap_text(text, font, self.width * 0.86)
            if len(lines) <= self.max_lines or size <= self.font_size * 0.55:
                break
            size = int(size * 0.86)
        bgr, alpha = render_strip(lines, self.width, font, stroke_w=self.stroke_w)
        y0 = (self.canvas_h - self.margin - bgr.shape[0]) if self.pos == "bottom" else int(self.canvas_h * 0.045)
        y0 = max(0, min(self.canvas_h - bgr.shape[0], y0))
        self._cache[text] = (bgr, alpha, y0)
        return self._cache[text]

    def cue_at(self, t_ms: int) -> str | None:
        cues = self.cues
        if not cues:
            return None
        if t_ms < self._last_t:
            self._i = 0
        self._last_t = t_ms
        i = self._i
        while i < len(cues) and cues[i].end_ms <= t_ms:
            i += 1
        self._i = i
        if i < len(cues) and cues[i].start_ms <= t_ms < cues[i].end_ms:
            return cues[i].text
        return None

    def paint(self, frame: np.ndarray, t_ms: int) -> bool:
        text = self.cue_at(t_ms)
        if not text:
            return False
        bgr, alpha, y0 = self._bake(text)
        h = bgr.shape[0]
        if y0 + h > frame.shape[0]:
            h = frame.shape[0] - y0
            bgr, alpha = bgr[:h], alpha[:h]
        if h <= 0:
            return False
        roi = frame[y0:y0 + h].astype(np.float32)
        a = alpha
        frame[y0:y0 + h] = np.clip(roi * (1.0 - a) + bgr * a, 0, 255).astype(np.uint8)
        return True
