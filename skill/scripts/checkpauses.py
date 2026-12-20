#!/usr/bin/env python3
"""停頓檢查：掃成片（或單幕）mp4，列出「畫面沒有在動」的區段。

用法：
  python checkpauses.py 成片.mp4 [--min-ms 250] [--thr 0.35] [--tail-sec 1.0] [--strict] [--json out.json]

原理：逐幀縮成 96×54 灰階，算平均絕對差異；差異 < --thr 視為靜止；
連續靜止 ≥ --min-ms 就列出。最後 --tail-sec 秒的結尾停留（正常 hold）不算停頓。
--cuts 幕切點檔（一行一個秒數）＋ --hold-max：切點前 ≤ hold-max 秒的靜止視為
「預期收尾停頓」（刻意讓每幕提早畫完留完整圖），不算停頓。
--strict：有停頓就回傳 exit code 1（給 CI／腳本用）。
"""
from __future__ import annotations

import argparse
import json
import sys

import cv2
import numpy as np


def scan(path: str, thr: float = 0.35, min_ms: int = 250, tail_sec: float = 1.0):
    """回傳 (pauses, total_sec, frames, fps)；pauses = [(start, end, dur)]（秒）。"""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise SystemExit(f"[err] 讀不到影片：{path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    prev = None
    i = 0
    runs: list[tuple[float, float]] = []
    run_start = None
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        g = cv2.resize(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY), (96, 54)).astype(np.int16)
        t = i / fps
        if prev is not None:
            if float(np.abs(g - prev).mean()) < thr:
                if run_start is None:
                    run_start = t
            elif run_start is not None:
                runs.append((run_start, t))
                run_start = None
        prev = g
        i += 1
    cap.release()
    if run_start is not None:
        runs.append((run_start, i / fps))
    total = i / fps
    pauses = []
    for a, b in runs:
        if (b - a) * 1000.0 >= min_ms and a < total - tail_sec:
            pauses.append((round(a, 2), round(b, 2), round(b - a, 2)))
    return pauses, total, i, fps


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="SketchWeave 停頓檢查")
    p.add_argument("video")
    p.add_argument("--min-ms", type=int, default=250, help="最短停頓時長（預設 250ms）")
    p.add_argument("--cuts", default=None, help="幕切點檔（一行一個秒數）")
    p.add_argument("--hold-max", type=float, default=1.8, help="切點前 ≤ 此秒數的靜止視為預期收尾（預設 1.8）")
    p.add_argument("--thr", type=float, default=0.35, help="靜止門檻（平均像素差，預設 0.35）")
    p.add_argument("--tail-sec", type=float, default=1.0, help="結尾保留秒數不列入（預設 1.0）")
    p.add_argument("--strict", action="store_true", help="有停頓就 exit 1")
    p.add_argument("--json", default=None, help="把結果寫成 JSON")
    args = p.parse_args(argv)

    pauses, total, frames, fps = scan(args.video, args.thr, args.min_ms, args.tail_sec)
    cuts = []
    if args.cuts:
        import re as _re
        for line in open(args.cuts, encoding="utf-8"):
            m = _re.search(r"-?\d+(?:\.\d+)?", line)
            if m:
                cuts.append(float(m.group(0)))
    print(f"[check] {args.video}  {total:.2f}s  {frames} frames  {fps:.1f} fps  "
          f"(thr={args.thr}, min={args.min_ms}ms)")
    real = []
    for a, b, d in pauses:
        exp = any(0.0 <= (c - a) <= args.hold_max + 1e-6 and -0.25 <= (c - b) <= 1.2 for c in cuts)
        tag = "  [收尾停頓，預期]" if exp else ""
        print(f"  pause {a:6.2f}–{b:6.2f}  ({d:.2f}s){tag}")
        if not exp:
            real.append((a, b, d))
    pauses = real
    if pauses:
        print(f"[!] {len(pauses)} 段停頓：下一個元素 startMs 太晚？一句一幕（拆幕）？句子間隔太大？")
    else:
        print("[ok] 沒有非預期停頓")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"video": args.video, "total": total, "pauses": pauses}, f,
                      ensure_ascii=False, indent=2)
    return 1 if (pauses and args.strict) else 0


if __name__ == "__main__":
    sys.exit(main())
