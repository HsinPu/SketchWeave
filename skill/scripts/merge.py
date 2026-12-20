#!/usr/bin/env python3
"""多幕合併：把多個 SketchWeave 成片依序接成一條 MP4。

用法：
  python merge.py --inputs s1.mp4 s2.mp4 s3.mp4 --output final.mp4 \
      [--transition slide|fade|wipe|smooth|circle|none] [--transition-ms 400]

預設 `slide`：上一幕最後的畫面停留 T 秒，新一幕的紙面從右側滑入蓋掉它（翻頁感）。
轉場時間由「上一幕尾巴多墊 T」+ xfade 重疊吃回，總長與各幕時間軸不變 → 旁白與字幕
不需要重算。輸入含音軌時自動退回無損硬切（concat demuxer）。
沒有 ffmpeg 時用 PyAV 重編碼（僅影像，音軌需要 ffmpeg）。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_TRANSITIONS = {
    "slide": "slideleft",
    "fade": "fade",
    "wipe": "wipeleft",
    "smooth": "smoothleft",
    "circle": "circleopen",
    "none": None,
}


def _ffprobe(path: Path, *args: str) -> str:
    fp = shutil.which("ffprobe")
    if not fp:
        return ""
    r = subprocess.run([fp, "-v", "error", *args, str(path)], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _duration(path: Path) -> float:
    out = _ffprobe(path, "-show_entries", "format=duration", "-of", "default=nw=1:nk=1")
    try:
        return float(out)
    except ValueError:
        return 0.0


def _has_audio(path: Path) -> bool:
    out = _ffprobe(path, "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0")
    return bool(out)


def _ffmpeg_xfade(inputs: list[Path], output: Path, transition: str, t: float) -> bool:
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    durs = [_duration(p) for p in inputs]
    if not durs[0] or any(d <= 0 for d in durs):
        return False
    parts = []
    for i in range(len(inputs)):
        if i < len(inputs) - 1:
            parts.append(f"[{i}:v]tpad=stop_mode=clone:stop_duration={t:.3f}[v{i}]")
        else:
            parts.append(f"[{i}:v]null[v{i}]")
    acc = durs[0]
    prev = "v0"
    for i in range(1, len(inputs)):
        out = f"x{i}"
        parts.append(f"[{prev}][v{i}]xfade=transition={transition}:duration={t:.3f}:offset={acc:.3f}[{out}]")
        prev = out
        acc += durs[i]
    cmd = [ff, "-y", "-loglevel", "error"]
    for p in inputs:
        cmd += ["-i", str(p)]
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{prev}]",
            "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(output)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode == 0


def _ffmpeg_concat(inputs: list[Path], output: Path) -> bool:
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for p in inputs:
            f.write(f"file '{p.resolve().as_posix()}'\n")
        list_path = f.name
    try:
        r = subprocess.run(
            [ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", list_path, "-c", "copy", str(output)],
            capture_output=True, text=True)
        if r.returncode == 0:
            return True
        # 串流參數不一致時重編碼
        r = subprocess.run(
            [ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", list_path, "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", str(output)],
            capture_output=True, text=True)
        return r.returncode == 0
    finally:
        try:
            Path(list_path).unlink()
        except OSError:
            pass


def _pyav_concat(inputs: list[Path], output: Path) -> bool:
    try:
        import av
    except ImportError:
        return False
    out = av.open(str(output), "w")
    out_v = None
    try:
        for p in inputs:
            inp = av.open(str(p))
            st = inp.streams.video[0]
            if out_v is None:
                out_v = out.add_stream("h264", rate=st.average_rate or 30)
                out_v.width, out_v.height = st.width, st.height
                out_v.pix_fmt = "yuv420p"
                out_v.options = {"crf": "20", "preset": "medium"}
            for frame in inp.decode(video=0):
                frame.pts = None
                if frame.width != out_v.width or frame.height != out_v.height:
                    frame = frame.reformat(width=out_v.width, height=out_v.height)
                for pkt in out_v.encode(frame):
                    out.mux(pkt)
            inp.close()
        if out_v is not None:
            for pkt in out_v.encode():
                out.mux(pkt)
    finally:
        out.close()
    return True


def merge(inputs: list[Path], output: Path, transition: str = "slide",
          transition_ms: int = 400) -> bool:
    output.parent.mkdir(parents=True, exist_ok=True)
    tr = _TRANSITIONS.get(transition, _TRANSITIONS["slide"])
    if (tr and len(inputs) > 1 and not any(_has_audio(p) for p in inputs)
            and _ffmpeg_xfade(inputs, output, tr, max(0.05, transition_ms / 1000.0))):
        return True
    if _ffmpeg_concat(inputs, output):
        return True
    return _pyav_concat(inputs, output)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="SketchWeave 多幕合併")
    p.add_argument("--inputs", nargs="+", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--transition", choices=list(_TRANSITIONS), default="slide",
                   help="幕間轉場：slide（翻頁，預設）/ fade / wipe / smooth / circle / none")
    p.add_argument("--transition-ms", type=int, default=400)
    args = p.parse_args(argv)
    ins = [Path(x) for x in args.inputs]
    for x in ins:
        if not x.exists():
            print(f"[err] 找不到 {x}")
            return 1
    out = Path(args.output)
    if merge(ins, out, args.transition, args.transition_ms):
        print(f"OUTPUT={out}")
        return 0
    print("[err] 合併失敗（缺 ffmpeg 且 PyAV 不可用）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
