#!/usr/bin/env python3
"""把最終 SRT 切成「一句一幕」的每幕檔：scene-XX.srt＋scene-XX.annotation.json＋cuts.txt。

內建節奏預設（2026-12 使用者定案，實際成片體感好很多）：
  - 每幕一句（一句一幕）
  - 元素提早 finish_early 秒畫完（預設 1.0）→ 句子結尾前留完整圖
  - 幕切點 cut = 下一句開始 − lead_cut（預設 0.05）→ 完整圖實際多停約 1.3 秒再翻頁
  - 元素 start = 該句開始 − 0.10 秒（3 幀）
  - 全部對齊 fps 影格、場景長度用整數影格（配 render --no-sync --hold-ms 0 不會漂移）

用法：
  python plan_scenes.py work/final.srt --work-dir work --img-dir img \
      [--canvas 720x1280] [--fps 30] [--audio audio/narration.mp3] \
      [--finish-early 1.0] [--lead-cut 0.05] [--start-early 100] [--tail-pad 0.6] \
      [--labels labels.json] [--prefix scene]

輸出：
  work/scene-01.srt、img/scene-01.annotation.json（每幕一個元素、region = 整張畫布）
  work/cuts.txt（切點秒數，一行一個，含最後總長 → 給 checkpauses --cuts 用）
  work/manifest.json（每幕 frames/ms/el_start/el_frames）
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path


def parse_srt(text: str) -> list[tuple[float, float, str]]:
    out = []
    for blk in re.split(r"\n\s*\n", text.strip()):
        ls = blk.strip().splitlines()
        if len(ls) < 3:
            continue
        m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", ls[1])
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        a = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        b = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        out.append((a, b, " ".join(ls[2:]).strip()))
    return out


def media_duration(path: str | Path) -> float | None:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def plan(cues, fps=30, total=None, lead_cut=0.05, finish_early=1.0, start_early=0.10,
         tail_pad=0.6):
    """回傳 (cuts_f, scenes)；scenes[i] = {f0,f1,fs,fe,cue}（全部以影格計）。"""
    n = len(cues)
    if total is None:
        total = cues[-1][1] + tail_pad
    cuts_f = [0]
    for i in range(1, n):
        c = cues[i][0] - lead_cut
        c = max(c, cues[i - 1][1])                  # 不能切在上一句結束前
        cuts_f.append(max(cuts_f[-1] + 1, int(math.ceil(c * fps))))
    cuts_f.append(max(cuts_f[-1] + 1, int(round(total * fps))))
    early_f = max(1, int(round(start_early * fps)))
    scenes = []
    for i, (a, b, _t) in enumerate(cues):
        f0, f1 = cuts_f[i], cuts_f[i + 1]
        c0 = f0 / fps
        fs = max(0, int(round((a - c0) * fps)) - early_f)
        fe = int(round((b - finish_early - c0) * fps))
        if fe - fs < int(round(0.9 * fps)):        # 句子太短 → 收尾停頓縮成 0.4 秒
            fe = int(round((b - min(finish_early, 0.4) - c0) * fps))
        fe = max(fs + 2, min(f1 - f0, fe))
        scenes.append({"f0": f0, "f1": f1, "fs": fs, "fe": fe, "cue": (a, b, _t)})
    return cuts_f, scenes


def ms_of_frames(n: int, fps: int) -> int:
    return int(round(n * 1000.0 / fps))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="一句一幕：final.srt → 每幕 srt＋annotation＋cuts")
    p.add_argument("srt")
    p.add_argument("--work-dir", required=True)
    p.add_argument("--img-dir", required=True)
    p.add_argument("--canvas", default="720x1280")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--audio", default=None, help="旁白音檔（總長 = 音長 + tail-pad）")
    p.add_argument("--finish-early", type=float, default=1.0)
    p.add_argument("--lead-cut", type=float, default=0.05)
    p.add_argument("--start-early", type=int, default=100, help="元素提早起畫 ms（預設 100）")
    p.add_argument("--tail-pad", type=float, default=0.6)
    p.add_argument("--labels", default=None, help="JSON：{sceneIndex: label} 或 {sceneIndex: {id,label}}")
    p.add_argument("--prefix", default="scene")
    args = p.parse_args(argv)

    W, H = [int(v) for v in args.canvas.lower().split("x")]
    cues = parse_srt(Path(args.srt).read_text(encoding="utf-8"))
    if not cues:
        print("[err] 讀不到 cue")
        return 1
    total = None
    if args.audio:
        d = media_duration(args.audio)
        if d:
            total = d + args.tail_pad
    cuts_f, scenes = plan(cues, fps=args.fps, total=total, lead_cut=args.lead_cut,
                          finish_early=args.finish_early, start_early=args.start_early / 1000.0,
                          tail_pad=args.tail_pad)
    labels = {}
    if args.labels:
        labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
    wd, imd = Path(args.work_dir), Path(args.img_dir)
    wd.mkdir(parents=True, exist_ok=True)
    imd.mkdir(parents=True, exist_ok=True)
    manifest = []
    for i, sc in enumerate(scenes, 1):
        f0, f1, fs, fe = sc["f0"], sc["f1"], sc["fs"], sc["fe"]
        a, b, text = sc["cue"]
        c0 = f0 / args.fps
        name = f"{args.prefix}-{i:02d}"
        (wd / f"{name}.srt").write_text(f"1\n{_ts(a - c0)} --> {_ts(b - c0)}\n{text}\n", encoding="utf-8")
        lab = labels.get(str(i)) or labels.get(i) or {}
        if isinstance(lab, str):
            lab = {"label": lab}
        eid = lab.get("id") or f"el{i:02d}"
        e = {"id": eid, "label": lab.get("label") or text[:14], "sequence": 1, "subtitle": text,
             "region": {"x": 0, "y": 0, "width": W, "height": H},
             "startMs": ms_of_frames(fs, args.fps), "durationMs": ms_of_frames(fe - fs, args.fps),
             "protect": []}
        ann = {"schema": "sketch-whiteboard/1", "sceneId": name,
               "canvas": {"width": W, "height": H},
               "renderHints": {"noSync": True, "holdMs": 0},
               "sceneDurationMs": ms_of_frames(f1 - f0, args.fps), "elements": [e]}
        (imd / f"{name}.annotation.json").write_text(json.dumps(ann, ensure_ascii=False, indent=2),
                                                    encoding="utf-8")
        manifest.append({"scene": name, "frames": f1 - f0, "ms": ms_of_frames(f1 - f0, args.fps),
                         "el_start": ms_of_frames(fs, args.fps), "el_frames": fe - fs,
                         "hold_frames": (f1 - f0) - fe})
        print(f"{name}: {f1 - f0} frames ({(f1 - f0) / args.fps:.2f}s)  el {fs / args.fps:.2f}s "
              f"+{(fe - fs) / args.fps:.2f}s  hold {(f1 - f0 - fe) / args.fps:.2f}s")
    (wd / "cuts.txt").write_text("\n".join(f"{f / args.fps:.3f}" for f in cuts_f[1:]) + "\n",
                                 encoding="utf-8")
    (wd / "manifest.json").write_text(json.dumps(
        {"fps": args.fps, "scenes": manifest, "total_frames": cuts_f[-1],
         "finish_early": args.finish_early, "lead_cut": args.lead_cut},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"total {cuts_f[-1]} frames = {cuts_f[-1] / args.fps:.3f}s  → {wd}/cuts.txt, {wd}/manifest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
