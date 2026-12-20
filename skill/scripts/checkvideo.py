#!/usr/bin/env python3
"""出片前檢查：尺寸／比例標記／幀率／長度／音軌。

用法：
  python checkvideo.py 成片.mp4 [--expect 9:16|16:9|auto] [--json out.json]

為什麼要這支：merge / render 輸出如果沒寫 SAR（ffprobe 顯示 N/A），
某些播放器（實測 Telegram 內建/網頁播放器）會把直式影片當成正方形壓扁。
這支會檢查 SAR 必須是 1:1、DAR 必須等於期望比例（預設 auto＝用尺寸推），
沒過就回傳 exit code 1，並印出修法：
  ffmpeg -i in.mp4 -vf setsar=1 -aspect 9:16 -c:v libx264 -crf 23 -c:a copy -movflags +faststart out.mp4
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys


def _ratio(s: str | None) -> tuple[int, int] | None:
    if not s or s in ("N/A", "0:1", "0/1"):
        return None
    for sep in (":", "/"):
        if sep in s:
            a, b = s.split(sep, 1)
            try:
                return int(a), int(b)
            except ValueError:
                return None
    return None


def same_ratio(display: str | None, w: int, h: int, tol: float = 0.01) -> bool:
    """DAR 字串（如 9:16）是否等於 w:h（容差 1%）。"""
    r = _ratio(display)
    if not r or r[1] == 0 or h == 0:
        return False
    return abs(r[0] / r[1] - w / h) <= tol


def probe(path: str) -> dict:
    ff = shutil.which("ffprobe")
    if not ff:
        raise SystemExit("[err] 找不到 ffprobe")
    r = subprocess.run([ff, "-v", "error", "-print_format", "json", "-show_streams",
                        "-show_format", path], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"[err] ffprobe 讀不到：{path}\n{r.stderr.strip()[:300]}")
    return json.loads(r.stdout)


def inspect(path: str, expect: str = "auto") -> tuple[list[str], list[str], dict]:
    """回傳 (fails, warns, info)。"""
    data = probe(path)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fails: list[str] = []
    warns: list[str] = []
    info: dict = {"path": path}
    if v is None:
        return ["沒有影像軌"], warns, info
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    sar = v.get("sample_aspect_ratio")
    dar = v.get("display_aspect_ratio")
    info.update({"width": w, "height": h, "sar": sar, "dar": dar,
                 "fps": v.get("avg_frame_rate"), "codec": v.get("codec_name"),
                 "pix_fmt": v.get("pix_fmt"), "frames": v.get("nb_frames"),
                 "duration": float(data.get("format", {}).get("duration") or 0),
                 "size": int(data.get("format", {}).get("size") or 0),
                 "audio": a.get("codec_name") if a else None})
    if w % 2 or h % 2:
        fails.append(f"寬高不是偶數（{w}x{h}）→ yuv420p 會出問題")
    if _ratio(sar) != (1, 1):
        fails.append(f"SAR 沒標或不是 1:1（{sar}）→ 播放器可能當正方形壓扁；"
                     "重壓時加 -vf setsar=1 -aspect <比例>")
    if expect != "auto":
        ew, eh = _ratio(expect) or (0, 0)
        if not (ew and eh and same_ratio(f"{ew}:{eh}", w, h)):
            fails.append(f"尺寸 {w}x{h} 不是期望的 {expect}")
    if _ratio(sar) == (1, 1) and not same_ratio(dar, w, h):
        warns.append(f"DAR 顯示 {dar}，但尺寸是 {w}x{h}（應為 {w}:{h}）")
    dur_v = float(v.get("duration") or info["duration"] or 0)
    if a is not None:
        dur_a = float(a.get("duration") or 0)
        if dur_a and abs(dur_a - dur_v) > 0.35:
            warns.append(f"音軌 {dur_a:.2f}s 與影像 {dur_v:.2f}s 差 {abs(dur_a - dur_v):.2f}s")
    else:
        warns.append("沒有音軌（靜音成片；若要發佈短影音請確認是否刻意）")
    return fails, warns, info


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="SketchWeave 出片檢查（尺寸／比例／長度／音軌）")
    p.add_argument("video")
    p.add_argument("--expect", default="auto", help="期望比例：auto | 9:16 | 16:9 | 1:1")
    p.add_argument("--json", default=None)
    args = p.parse_args(argv)
    fails, warns, info = inspect(args.video, args.expect)
    print(f"[check] {args.video}")
    print(f"  {info['width']}x{info['height']}  SAR {info['sar']}  DAR {info['dar']}  "
          f"{info['fps']} fps  {info['duration']:.2f}s  {info['codec']}/{info['pix_fmt']}  "
          f"audio={info['audio']}  {info['size']/1e6:.2f}MB")
    for w in warns:
        print(f"  [warn] {w}")
    for f in fails:
        print(f"  [FAIL] {f}")
    if fails:
        print("[!] 出片檢查沒過：修好再交付（setsar/比例）。")
    else:
        print("[ok] 出片檢查通過")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"fails": fails, "warns": warns, "info": info}, fh, ensure_ascii=False, indent=2)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
