"""程序化鉛筆素材與筆尖疊圖（不依賴外部圖片、無任何品牌字樣）。

build_pen(height_px, angle=0)       -> (bgra uint8, (anchor_x, anchor_y))
build_pen_set(height_px, angles)    -> {angle_deg: (bgra, anchor)}（以筆尖為軸旋轉）

鉛筆以「沿筆身 / 垂直筆身」的局部座標繪製：筆桿、木頭、筆芯各分三個面
（亮面 / 中間 / 暗面）做出六角筆的立體感，再加高光條、金屬箍與橡皮擦圓頭。
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def _draw_pen(height_px: int) -> tuple[Image.Image, tuple[float, float]]:
    """在超取樣畫布上畫一支斜放的鉛筆；回傳 (RGBA 圖, 筆尖座標)。"""
    ss = 4
    H0 = max(120, int(height_px)) * ss
    W0 = int(H0 * 0.58)
    pad = int(H0 * 0.34)          # 旋轉用的留白
    W, H = W0 + 2 * pad, H0 + 2 * pad

    axis = np.array([0.500, -0.866], np.float32)      # 由筆尖往筆尾（右上）
    perp = np.array([-axis[1], axis[0]], np.float32)  # 垂直筆身（正 = 右下側 = 暗面）
    tip = np.array([pad + W0 * 0.14, pad + H0 * 0.97], np.float32)

    def P(along: float, across: float) -> tuple[float, float]:
        v = tip + axis * (along * H0) + perp * (across * H0)
        return (float(v[0]), float(v[1]))

    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    L_LEAD, L_WOOD, L_BODY, L_FER, L_END = 0.046, 0.150, 0.792, 0.845, 0.905
    HW = 0.046            # 筆桿半寬（相對 H0）
    HW_TIP = 0.010        # 筆芯根部半寬

    BODY = ((112, 123, 137), (66, 77, 92), (40, 47, 58))
    WOOD = ((244, 215, 172), (223, 189, 140), (187, 149, 100))
    LEAD = ((92, 98, 108), (40, 43, 49), (25, 27, 32))
    FER = ((216, 221, 228), (172, 179, 188), (120, 127, 137))
    ERA = ((244, 172, 160), (224, 139, 126), (182, 102, 92))
    GROOVE = (116, 123, 133)

    def facet(a0: float, a1: float, hw0: float, hw1: float, cols, fr=(0.34, 0.28)):
        """a0→a1 這一段的筆身，切成亮／中／暗三個面。"""
        c_l, c_m, c_d = cols
        for lo, hi, col in ((-1.0, -fr[0], c_l), (-fr[0], fr[1], c_m), (fr[1], 1.0, c_d)):
            d.polygon([P(a0, lo * hw0), P(a0, hi * hw0), P(a1, hi * hw1), P(a1, lo * hw1)],
                      fill=col + (255,))

    # ── 橡皮擦（圓頭）──
    facet(L_FER, L_END, HW * 0.94, HW * 0.94, ERA)
    cap = [P(L_END, -HW * 0.94)]
    for t in np.linspace(-np.pi / 2, np.pi / 2, 28):
        cap.append(P(L_END + HW * 0.80 * float(np.cos(t)), HW * 0.94 * float(np.sin(t))))
    cap.append(P(L_END, HW * 0.94))
    d.polygon(cap, fill=ERA[1] + (255,))
    # 橡皮擦亮面（左上角一小塊）
    d.polygon([P(L_FER + 0.004, -HW * 0.78), P(L_END, -HW * 0.78), P(L_END, -HW * 0.42),
               P(L_FER + 0.004, -HW * 0.42)], fill=ERA[0] + (255,))

    # ── 金屬箍 ──
    facet(L_BODY, L_FER, HW, HW * 1.05, FER, fr=(0.36, 0.30))
    for a in (L_BODY + 0.006, L_FER - 0.006):
        d.line([P(a, -HW * 0.98), P(a, HW * 0.98)], fill=GROOVE + (255,),
               width=max(1, int(H0 * 0.0022)))

    # ── 筆桿（六角：亮／中／暗三面 + 高光條）──
    facet(L_WOOD, L_BODY, HW, HW, BODY, fr=(0.34, 0.28))
    d.polygon([P(L_WOOD + 0.012, -HW * 0.56), P(L_BODY - 0.012, -HW * 0.56),
               P(L_BODY - 0.012, -HW * 0.44), P(L_WOOD + 0.012, -HW * 0.44)],
              fill=(130, 141, 156, 255))
    # 筆桿兩道細亮邊，讓邊緣不那麼死
    d.line([P(L_WOOD + 0.006, -HW * 0.985), P(L_BODY - 0.006, -HW * 0.985)],
           fill=(120, 131, 145, 255), width=max(1, int(H0 * 0.0018)))

    # ── 削尖的木頭 ──
    facet(L_LEAD, L_WOOD, HW_TIP, HW, WOOD, fr=(0.36, 0.26))
    # 木頭與筆桿交界的一小道暗線
    d.line([P(L_WOOD, -HW * 0.99), P(L_WOOD, HW * 0.99)], fill=WOOD[2] + (255,),
           width=max(1, int(H0 * 0.0016)))

    # ── 筆芯 ──
    facet(0.0, L_LEAD, 0.0, HW_TIP, LEAD, fr=(0.36, 0.30))

    # ── 陰影：整體剪影 → 位移 → 模糊 ──
    sil = Image.new("L", (W, H), 0)
    ds = ImageDraw.Draw(sil)
    out = [P(0.0, 0.0), P(L_LEAD, HW_TIP), P(L_WOOD, HW), P(L_BODY, HW), P(L_END, HW * 0.94)]
    for t in np.linspace(np.pi / 2, -np.pi / 2, 24):
        out.append(P(L_END + HW * 0.80 * float(np.cos(t)), HW * 0.94 * float(np.sin(t))))
    out += [P(L_BODY, -HW), P(L_WOOD, -HW), P(L_LEAD, -HW_TIP)]
    ds.polygon(out, fill=255)
    sil = sil.filter(ImageFilter.GaussianBlur(max(2.0, H0 * 0.014)))
    off = (int(W0 * 0.024), int(H0 * 0.018))
    sil = sil.transform(sil.size, Image.AFFINE, (1, 0, -off[0], 0, 1, -off[1]), resample=Image.BILINEAR)
    a = (np.asarray(sil).astype(np.float32) * 0.26).astype(np.uint8)
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow.putalpha(Image.fromarray(a, mode="L"))
    shadow.alpha_composite(im)

    out_w, out_h = W // ss, H // ss
    im = im.resize((out_w, out_h), Image.LANCZOS)
    return im, (tip[0] / ss, tip[1] / ss)


def _to_bgra(im: Image.Image) -> np.ndarray:
    arr = np.asarray(im)
    return arr[:, :, [2, 1, 0, 3]].copy()


_CACHE: dict[tuple[int, int], tuple[np.ndarray, tuple[int, int]]] = {}


def build_pen(height_px: int, angle: float = 0.0) -> tuple[np.ndarray, tuple[int, int]]:
    """回傳指定旋轉角（度，逆時針為正，以筆尖為軸）的 (BGRA, anchor)。"""
    key = (int(height_px), int(round(angle)))
    if key in _CACHE:
        bgra, anchor = _CACHE[key]
        return bgra.copy(), anchor
    im, (ax, ay) = _draw_pen(int(height_px))
    if abs(angle) > 1e-3:
        im = im.rotate(-angle, resample=Image.BICUBIC, center=(ax, ay))
    bgra = _to_bgra(im)
    anchor = (int(round(ax)), int(round(ay)))
    _CACHE[key] = (bgra, anchor)
    return bgra.copy(), anchor


def build_pen_set(height_px: int, angles=(-24, -12, 0, 12, 24)) -> dict[int, tuple[np.ndarray, tuple[int, int]]]:
    return {int(a): build_pen(height_px, a) for a in angles}


class PenOverlay:
    """把鉛筆疊到畫面上（筆尖對齊 xy），可帶傾斜與抬起（半透明）。"""

    def __init__(self, bgra: np.ndarray, anchor: tuple[int, int]):
        self.bgr = bgra[:, :, :3].astype(np.float32)
        self.alpha = (bgra[:, :, 3:4].astype(np.float32) / 255.0)
        self.ax, self.ay = anchor
        self.h, self.w = bgra.shape[:2]

    def stamp(self, frame: np.ndarray, x: float, y: float, opacity: float = 1.0) -> None:
        if opacity <= 0.02:
            return
        fh, fw = frame.shape[:2]
        x0 = int(round(x - self.ax))
        y0 = int(round(y - self.ay))
        fx0, fy0 = max(0, x0), max(0, y0)
        fx1, fy1 = min(fw, x0 + self.w), min(fh, y0 + self.h)
        if fx1 <= fx0 or fy1 <= fy0:
            return
        sx0, sy0 = fx0 - x0, fy0 - y0
        sx1, sy1 = sx0 + (fx1 - fx0), sy0 + (fy1 - fy0)
        roi = frame[fy0:fy1, fx0:fx1].astype(np.float32)
        a = self.alpha[sy0:sy1, sx0:sx1] * opacity
        b = self.bgr[sy0:sy1, sx0:sx1]
        frame[fy0:fy1, fx0:fx1] = np.clip(roi * (1.0 - a) + b * a, 0, 255).astype(np.uint8)
