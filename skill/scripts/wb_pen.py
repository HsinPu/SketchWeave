"""程序化鉛筆素材與筆尖疊圖（不依賴外部圖片、無任何品牌字樣）。

build_pen(height_px)            -> (bgra uint8, (anchor_x, anchor_y))
build_pen_set(height_px, angles)-> {angle_deg: (bgra, anchor)}（以筆尖為軸旋轉，供動態筆觸用）

anchor 為筆尖在圖中的座標；疊圖時會把 anchor 對齊到目前筆尖位置。
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def _draw_pen(height_px: int) -> tuple[Image.Image, tuple[float, float]]:
    """在超取樣畫布上畫一支斜放的鉛筆；回傳 (RGBA 圖, 筆尖座標)。"""
    ss = 3
    H0 = max(120, int(height_px)) * ss
    W0 = int(H0 * 0.58)
    pad = int(H0 * 0.34)          # 旋轉用的留白
    W, H = W0 + 2 * pad, H0 + 2 * pad

    axis = np.array([0.500, -0.866], np.float32)      # 由筆尖往筆尾（右上）
    perp = np.array([-axis[1], axis[0]], np.float32)  # 垂直於筆身
    tip = np.array([pad + W0 * 0.14, pad + H0 * 0.97], np.float32)

    def pt(along: float, across: float) -> tuple[float, float]:
        v = tip + axis * (along * H0) + perp * (across * H0)
        return (float(v[0]), float(v[1]))

    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    L_LEAD, L_WOOD, L_BODY, L_FER, L_END = 0.052, 0.150, 0.790, 0.845, 0.915
    W_TIP, W_NECK, W_BODY, W_FER, W_END = 0.010, 0.040, 0.040, 0.043, 0.038

    # 橡皮擦（尾端，圓頭）
    d.polygon([pt(L_BODY + (L_END - L_BODY) * 0.78, W_END),
               pt(L_END, W_END * 0.55),
               pt(L_END + 0.012, 0.0),
               pt(L_END, -W_END * 0.55),
               pt(L_BODY + (L_END - L_BODY) * 0.78, -W_END)], fill=(222, 138, 126, 255))
    # 金屬箍
    d.polygon([pt(L_BODY, W_BODY), pt(L_FER, W_FER), pt(L_FER, -W_FER), pt(L_BODY, -W_BODY)],
              fill=(176, 181, 189, 255))
    d.line([pt(L_BODY + 0.008, W_BODY * 0.92), pt(L_BODY + 0.008, -W_BODY * 0.92)],
           fill=(140, 146, 155, 255), width=max(1, ss))
    # 筆桿（石墨色）
    d.polygon([pt(L_WOOD, W_BODY), pt(L_BODY, W_BODY * 0.97), pt(L_BODY, -W_BODY * 0.97),
               pt(L_WOOD, -W_BODY)], fill=(58, 62, 70, 255))
    # 筆桿高光條
    d.polygon([pt(L_WOOD + 0.01, -W_BODY * 0.22), pt(L_BODY - 0.02, -W_BODY * 0.22),
               pt(L_BODY - 0.02, -W_BODY * 0.50), pt(L_WOOD + 0.01, -W_BODY * 0.50)],
              fill=(96, 102, 113, 255))
    # 削尖的木頭
    d.polygon([pt(L_LEAD, W_NECK), pt(L_WOOD, W_BODY), pt(L_WOOD, -W_BODY), pt(L_LEAD, -W_NECK)],
              fill=(228, 197, 150, 255))
    # 木頭陰影側
    d.polygon([pt(L_LEAD, W_NECK), pt(L_WOOD, W_BODY), pt(L_WOOD, W_BODY * 0.45),
               pt(L_LEAD + 0.02, W_NECK * 0.6)], fill=(205, 172, 124, 255))
    # 筆芯
    d.polygon([pt(0.0, 0.0), pt(L_LEAD, W_TIP * 1.9), pt(L_LEAD, -W_TIP * 1.9)],
              fill=(38, 40, 46, 255))

    # 陰影：整體剪影 → 位移 → 模糊
    sil = Image.new("L", (W, H), 0)
    ds = ImageDraw.Draw(sil)
    ds.polygon([pt(0.0, 0.0), pt(L_LEAD, W_NECK), pt(L_WOOD, W_BODY), pt(L_BODY, W_BODY),
                pt(L_END, W_END), pt(L_END + 0.012, 0.0), pt(L_END, -W_END),
                pt(L_BODY, -W_BODY), pt(L_WOOD, -W_BODY), pt(L_LEAD, -W_NECK)], fill=255)
    sil = sil.filter(ImageFilter.GaussianBlur(max(2.0, H0 * 0.016)))
    off = (int(W0 * 0.030), int(H0 * 0.022))
    sil = sil.transform(sil.size, Image.AFFINE, (1, 0, -off[0], 0, 1, -off[1]), resample=Image.BILINEAR)
    a = (np.asarray(sil).astype(np.float32) * 0.30).astype(np.uint8)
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
