#!/usr/bin/env python3
"""產生 examples/ 的示範插圖（程式手繪：燈泡、書堆、火箭）並跑完整流程。

用法：
  skill/.venv/Scripts/python.exe examples/make_demo.py

輸出（examples/）：
  demo.png                1600×900 插圖
  demo.annotation.json    自動分區結果（3 個元素 + 字幕）
  demo-check.png          編號檢查圖
  demo.srt                3 句示範字幕
  demo.mp4                720×1280 直式成片（無音軌）
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = ROOT / "skill" / "scripts"

W, H = 1600, 900
SS = 2  # 超取樣

PAPER = (245, 235, 215)
INK = (52, 52, 56)
RED = (214, 96, 84)
ORANGE = (232, 162, 72)
BLUE = (74, 132, 190)
YELLOW = (246, 214, 110)


def ellipse_pts(cx, cy, rx, ry, n=72, jit=0.0, seed=0):
    rng = np.random.default_rng(seed)
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    x = cx + rx * np.cos(t) + rng.normal(0, jit, n)
    y = cy + ry * np.sin(t) + rng.normal(0, jit, n)
    return [(float(a), float(b)) for a, b in zip(x, y)]


class Pen:
    """邏輯座標（W×H）作畫，內部乘上超取樣倍率。"""

    def __init__(self, draw: ImageDraw.ImageDraw, ss: int):
        self.d = draw
        self.ss = ss

    def _s(self, pts):
        return [(x * self.ss, y * self.ss) for x, y in pts]

    def fill(self, pts, color):
        self.d.polygon(self._s(pts), fill=color)

    def fill_rect(self, x0, y0, x1, y1, color):
        self.d.rectangle([x0 * self.ss, y0 * self.ss, x1 * self.ss, y1 * self.ss], fill=color)

    def stroke(self, pts, width=6, color=INK, closed=False, jit=1.4, n=8, seed=0):
        """沿折線抖動描邊（手繪感）。"""
        rng = np.random.default_rng(seed)
        seq = list(pts) + ([pts[0]] if closed else [])
        out = []
        for (ax, ay), (bx, by) in zip(seq[:-1], seq[1:]):
            xs = np.linspace(ax, bx, n, endpoint=False) + rng.normal(0, jit, n)
            ys = np.linspace(ay, by, n, endpoint=False) + rng.normal(0, jit, n)
            out.extend(zip(xs.tolist(), ys.tolist()))
        out.append(seq[-1])
        self.d.line(self._s(out), fill=color, width=int(width * self.ss), joint="curve")

    def rect(self, x0, y0, x1, y1, width=6, color=INK, seed=0):
        self.stroke([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], width, color, True, seed=seed)

    def ellipse(self, cx, cy, rx, ry, width=6, color=INK, seed=0):
        self.stroke(ellipse_pts(cx, cy, rx, ry, 56, 1.2, seed), width, color, True, 0.0, 2)

    def line(self, a, b, width=6, color=INK, seed=0):
        self.stroke([a, b], width, color, False, 1.2, 8, seed)


def draw_bulb(p: Pen):
    cx, cy = 300, 330
    p.fill(ellipse_pts(cx, cy, 126, 134), YELLOW)
    p.ellipse(cx, cy, 138, 146, 6, INK, seed=1)
    # 燈座
    p.rect(cx - 46, cy + 138, cx + 46, cy + 168, 6, INK, seed=4)
    p.rect(cx - 40, cy + 172, cx + 40, cy + 206, 6, INK, seed=8)
    for i in range(3):
        p.line((cx - 44, cy + 178 + i * 9), (cx + 44, cy + 178 + i * 9), 4, INK, seed=20 + i)
    # 燈絲
    p.stroke([(cx - 28, cy + 60), (cx - 16, cy - 20), (cx, cy + 30), (cx + 16, cy - 20), (cx + 28, cy + 60)],
             5, INK, False, 1.0, 6, seed=5)
    # 光芒
    for i, ang in enumerate([-150, -120, -90, -60, -30, 0]):
        a = math.radians(ang)
        p.line((cx + math.cos(a) * 170, cy + math.sin(a) * 178),
               (cx + math.cos(a) * 220, cy + math.sin(a) * 226), 6, ORANGE, seed=30 + i)


def draw_books(p: Pen):
    books = [(690, 560, 1020, 636, BLUE), (724, 478, 986, 552, ORANGE), (756, 398, 954, 470, RED)]
    for k, (x0, y0, x1, y1, col) in enumerate(books):
        p.fill_rect(x0 + 8, y0 + 8, x1 - 8, y1 - 8, col)
        p.rect(x0, y0, x1, y1, 6, INK, seed=40 + k * 5)
        p.line((x0 + 26, y0 + 14), (x0 + 26, y1 - 14), 4, INK, seed=60 + k)
        p.line((x1 - 30, y0 + 14), (x1 - 30, y1 - 14), 4, INK, seed=70 + k)


def draw_rocket(p: Pen):
    cx, cy = 1330, 360
    p.fill(ellipse_pts(cx, cy, 76, 174), (252, 252, 250))
    p.ellipse(cx, cy, 78, 176, 6, INK, seed=90)
    # 窗
    p.fill(ellipse_pts(cx, cy - 52, 35, 35), BLUE)
    p.ellipse(cx, cy - 52, 36, 36, 5, INK, seed=91)
    # 尾翼
    left = [(cx - 72, cy + 92), (cx - 138, cy + 186), (cx - 64, cy + 166)]
    right = [(cx + 72, cy + 92), (cx + 138, cy + 186), (cx + 64, cy + 166)]
    p.fill(left, RED)
    p.fill(right, RED)
    p.stroke(left, 6, INK, True, seed=92)
    p.stroke(right, 6, INK, True, seed=93)
    # 尾焰
    flame = [(cx - 34, cy + 178), (cx, cy + 266), (cx + 34, cy + 178)]
    p.fill(flame, ORANGE)
    p.stroke(flame, 5, ORANGE, True, seed=94)
    # 速度線
    for i, dx in enumerate((-118, -100, -132)):
        p.line((cx + dx, cy + 20 + i * 26), (cx + dx - 56, cy + 20 + i * 26), 5, BLUE, seed=100 + i)


def make_illustration() -> Image.Image:
    img = Image.new("RGB", (W * SS, H * SS), PAPER)
    p = Pen(ImageDraw.Draw(img), SS)
    draw_bulb(p)
    draw_books(p)
    draw_rocket(p)
    return img.resize((W, H), Image.LANCZOS)


def main() -> int:
    img = make_illustration()
    png = HERE / "demo.png"
    img.save(png)
    print(f"[ok] {png}")

    srt = HERE / "demo.srt"
    srt.write_text(
        "1\n00:00:00,150 --> 00:00:02,900\n一個好點子，先畫成一個燈泡。\n\n"
        "2\n00:00:03,000 --> 00:00:05,600\n把想法堆成一本一本的書。\n\n"
        "3\n00:00:05,700 --> 00:00:08,600\n最後，讓它升空。\n",
        encoding="utf-8", newline="\n")

    py = sys.executable

    def run(*a):
        subprocess.run([py, *a], check=True)

    run(str(SCRIPTS / "autoregion.py"), str(png), "--out", str(HERE / "demo.annotation.json"),
        "--preview", str(HERE / "demo-check.png"), "--duration-ms", "8800", "--max-elements", "4")

    ann_path = HERE / "demo.annotation.json"
    ann = json.loads(ann_path.read_text(encoding="utf-8"))
    subs = ["一個好點子，先畫成一個燈泡。", "把想法堆成一本一本的書。", "最後，讓它升空。"]
    labels = ["燈泡：好點子", "書堆：累積", "火箭：升空"]
    els = ann["elements"]
    for i, e in enumerate(els):
        e["subtitle"] = subs[i] if i < len(subs) else ""
        e["label"] = labels[i] if i < len(labels) else f"元素 {i + 1}"
    with open(ann_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(ann, f, ensure_ascii=False, indent=2)
    print(f"[ok] {ann_path}  ({len(els)} elements)")

    run(str(SCRIPTS / "render.py"), str(png), str(ann_path), str(HERE / "demo.mp4"),
        "--size", "9:16", "--long-edge", "1280", "--srt", str(srt))
    return 0


if __name__ == "__main__":
    sys.exit(main())
