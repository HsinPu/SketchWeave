#!/usr/bin/env python3
"""多幕合併：把多個 SketchWeave 成片依序接成一條 MP4。

用法：
  python merge.py --inputs s1.mp4 s2.mp4 s3.mp4 --output final.mp4

優先 ffmpeg concat demuxer 無損拼接（-c copy）；沒有 ffmpeg 時用 PyAV 重編碼
（僅影像，音軌需要 ffmpeg）。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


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


def merge(inputs: list[Path], output: Path) -> bool:
    output.parent.mkdir(parents=True, exist_ok=True)
    if _ffmpeg_concat(inputs, output):
        return True
    return _pyav_concat(inputs, output)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="SketchWeave 多幕合併")
    p.add_argument("--inputs", nargs="+", required=True)
    p.add_argument("--output", required=True)
    args = p.parse_args(argv)
    ins = [Path(x) for x in args.inputs]
    for x in ins:
        if not x.exists():
            print(f"[err] 找不到 {x}")
            return 1
    out = Path(args.output)
    if merge(ins, out):
        print(f"OUTPUT={out}")
        return 0
    print("[err] 合併失敗（缺 ffmpeg 且 PyAV 不可用）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
