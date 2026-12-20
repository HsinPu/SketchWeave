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
from fractions import Fraction
import subprocess
import sys
import tempfile
from pathlib import Path

_TRANSITIONS = {
    "flip": "flip",
    "slide": "slideleft",
    "fade": "fade",
    "wipe": "wipeleft",
    "smooth": "smoothleft",
    "circle": "circleopen",
    "none": None,
}


def _flip_frame(old, new, p: float):
    """單幀翻頁：舊頁以左緣為軸翻走（透視擠壓＋明暗＋陰影），露出新頁。"""
    import math

    import cv2
    import numpy as np

    h, w = new.shape[:2]
    th = p * (math.pi / 2.0)
    c, s = math.cos(th), math.sin(th)
    xr = max(0.0, w * c)
    dy = h * 0.08 * s
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[0, 0], [xr, -dy], [xr, h + dy], [0, h]])
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(old, M, (w, h), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), M, (w, h),
                               flags=cv2.INTER_NEAREST)
    out = new.copy()
    if xr < w - 2:                      # 翻起頁面投在新頁上的柔和陰影
        sw = int(w * 0.08) + 1
        x0, x1 = int(xr), min(w, int(xr) + sw)
        if x1 > x0:
            grad = np.linspace(0.30 * s, 0.0, x1 - x0, dtype=np.float32)[None, :, None]
            out[:, x0:x1] = (out[:, x0:x1].astype(np.float32) * (1 - grad)).astype(np.uint8)
    shade = 1.0 - 0.20 * s              # 翻面時整體略暗
    wp = (warped.astype(np.float32) * shade).astype(np.uint8)
    m = mask > 127
    out[m] = wp[m]
    if xr > 2:                          # 頁緣亮線
        cv2.line(out, (int(xr), int(-dy)), (int(xr), int(h + dy)), (250, 244, 232), 2, cv2.LINE_AA)
    return out


def _ffmpeg_flip(inputs: list[Path], output: Path, t: float) -> bool:
    """翻頁轉場：自訂逐幀合成，用 ffmpeg 管線編碼。總長不變（各幕時間軸不動）。"""
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    try:
        import cv2
    except ImportError:
        return False
    caps = [cv2.VideoCapture(str(p)) for p in inputs]
    proc = None
    try:
        if any(not c.isOpened() for c in caps):
            return False
        fps = caps[0].get(cv2.CAP_PROP_FPS) or 30.0
        w = int(caps[0].get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(caps[0].get(cv2.CAP_PROP_FRAME_HEIGHT))
        n_t = max(2, int(round(t * fps)))
        proc = subprocess.Popen(
            [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
             "-s", f"{w}x{h}", "-r", f"{fps:.3f}", "-i", "-", "-vf", "setsar=1",
             "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(output)],
            stdin=subprocess.PIPE)
        old_last = None
        for idx, cap in enumerate(caps):
            if idx > 0 and old_last is not None:
                head = []
                for _ in range(n_t):
                    ok, fr = cap.read()
                    if not ok:
                        break
                    head.append(fr)
                for k, fr in enumerate(head):          # 新幕前 n_t 幀 → 與舊頁翻頁合成
                    proc.stdin.write(_flip_frame(old_last, fr, (k + 1.0) / len(head)).tobytes())
            while True:
                ok, fr = cap.read()
                if not ok:
                    break
                proc.stdin.write(fr.tobytes())
                old_last = fr
        proc.stdin.close()
        proc.wait()
        return proc.returncode == 0
    finally:
        for c in caps:
            c.release()
        if proc is not None and proc.poll() is None:
            proc.kill()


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
    parts.append(f"[{prev}]setsar=1[vs]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "[vs]",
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
             "-i", list_path, "-vf", "setsar=1", "-c:v", "libx264", "-crf", "20",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(output)],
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
                try:
                    out_v.codec_context.sample_aspect_ratio = Fraction(1, 1)
                except Exception:
                    pass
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


def merge(inputs: list[Path], output: Path, transition: str = "flip",
          transition_ms: int = 450) -> bool:
    output.parent.mkdir(parents=True, exist_ok=True)
    tr = _TRANSITIONS.get(transition, _TRANSITIONS["flip"])
    if tr and len(inputs) > 1 and not any(_has_audio(p) for p in inputs):
        t = max(0.05, transition_ms / 1000.0)
        if tr == "flip":
            if _ffmpeg_flip(inputs, output, t):
                return True
        elif _ffmpeg_xfade(inputs, output, tr, t):
            return True
    if _ffmpeg_concat(inputs, output):
        return True
    return _pyav_concat(inputs, output)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="SketchWeave 多幕合併")
    p.add_argument("--inputs", nargs="+", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--transition", choices=list(_TRANSITIONS), default="flip",
                   help="幕間轉場：flip（翻頁，預設）/ slide / fade / wipe / smooth / circle / none")
    p.add_argument("--transition-ms", type=int, default=450)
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
