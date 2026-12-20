#!/usr/bin/env python3
"""SRT 解析 + 分鏡建議（每幕 25–35 秒），給 SketchWeave 工作流第 1 步用。

用法：
  python srtkit.py <字幕.srt> [--target-sec 30] [--min-sec 25] [--max-sec 35] [--out plan.json]

stdout：JSON {cues:[{index,startMs,endMs,durMs,text}], scenes:[{sceneIndex,startMs,endMs,
sceneDurationMs,cueRange:[a,b],text}]}
stderr：人類可讀摘要
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from wb_subs import Cue, parse_srt


def group_scenes(cues: list[Cue], target_sec: float, min_sec: float,
                 max_sec: float) -> list[dict]:
    scenes: list[dict] = []
    bucket: list[Cue] = []
    t_ms, lo_ms, hi_ms = target_sec * 1000, min_sec * 1000, max_sec * 1000

    def flush() -> None:
        if not bucket:
            return
        start, end = bucket[0].start_ms, bucket[-1].end_ms
        scenes.append({
            "sceneIndex": len(scenes) + 1,
            "startMs": start,
            "endMs": end,
            "sceneDurationMs": max(0, end - start),
            "cueRange": [bucket[0].index, bucket[-1].index],
            "text": " ".join(c.text for c in bucket).strip(),
        })
        bucket.clear()

    for cue in cues:
        if bucket and cue.end_ms - bucket[0].start_ms > hi_ms:
            flush()
        bucket.append(cue)
        span = bucket[-1].end_ms - bucket[0].start_ms
        if span >= t_ms and span >= lo_ms:
            flush()
    flush()
    return scenes


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="SRT 解析 + 分鏡建議")
    p.add_argument("srt")
    p.add_argument("--target-sec", type=float, default=30.0)
    p.add_argument("--min-sec", type=float, default=25.0)
    p.add_argument("--max-sec", type=float, default=35.0)
    p.add_argument("--out", default=None, help="把 JSON 也寫到檔案")
    args = p.parse_args(argv)

    try:
        raw = Path(args.srt).read_text(encoding="utf-8-sig", errors="replace")
    except OSError as e:
        print(f"[err] 讀不到字幕: {e}", file=sys.stderr)
        return 1
    cues = parse_srt(raw)
    if not cues:
        print("[err] 解析不到任何字幕條，請檢查 SRT 格式", file=sys.stderr)
        return 1
    scenes = group_scenes(cues, args.target_sec, args.min_sec, args.max_sec)
    total_ms = cues[-1].end_ms - cues[0].start_ms
    print(f"字幕 {len(cues)} 句 / 總長 {total_ms / 1000:.1f}s / 建議 {len(scenes)} 幕",
          file=sys.stderr)
    for s in scenes:
        print(f"  幕{s['sceneIndex']:>2}  {s['startMs'] / 1000:6.1f}–{s['endMs'] / 1000:6.1f}s"
              f" ({s['sceneDurationMs'] / 1000:4.1f}s, 字幕 {s['cueRange'][0]}–{s['cueRange'][1]}): "
              f"{s['text'][:36]}", file=sys.stderr)

    payload = {
        "cues": [{"index": c.index, "startMs": c.start_ms, "endMs": c.end_ms,
                  "durMs": c.dur_ms, "text": c.text} for c in cues],
        "scenes": scenes,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"  → {args.out}", file=sys.stderr)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
