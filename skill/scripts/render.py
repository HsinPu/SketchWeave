#!/usr/bin/env python3
"""SketchWeave 渲染 CLI：插圖 + 標註 → 白板手繪動畫 MP4。

用法：
  python render.py <圖片> <標註.json> <輸出.mp4>
      [--size auto|9:16|16:9|1:1|720x1280] [--long-edge 1080]
      [--fps 30] [--crf 20] [--ink-ratio 0.62] [--fill bloom|wipe]
      [--no-pen] [--pen-scale 1.0]
      [--srt 字幕.srt] [--no-subs] [--sub-pos bottom|top] [--sub-scale 1.0] [--sub-font 路徑]
      [--audio 旁白.mp3] [--no-sync] [--total-ms N] [--hold-ms 650]
      [--force] [--keep-raw] [--quiet]

末行固定輸出：OUTPUT=<路徑>
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from wb_common import (PAPER_HEX, AnnotationError, imread_unicode, load_annotation,
                       parse_size, validate_annotation)
from wb_render import RenderConfig, Renderer, encode_h264, media_duration_ms
from wb_subs import load_srt


def _parse_args(argv=None):
    p = argparse.ArgumentParser(description="SketchWeave 白板手繪動畫渲染器")
    p.add_argument("image", help="插圖路徑（淺色紙底 + 墨線 + 色塊）")
    p.add_argument("annotation", help="標註 JSON 路徑")
    p.add_argument("output", help="輸出 MP4 路徑")
    p.add_argument("--size", default="auto", help="auto | 9:16 | 16:9 | 1:1 | WxH（預設 auto）")
    p.add_argument("--long-edge", type=int, default=1080, help="auto / 比例尺寸的長邊像素（預設 1080）")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--crf", type=int, default=20, help="H.264 CRF（越大檔案越小，預設 20）")
    p.add_argument("--ink-ratio", type=float, default=0.62, help="每個元素 ink 段佔比（預設 0.62）")
    p.add_argument("--ink-block", type=int, default=None, help="墨線閾值區塊（預設自動：柔邊圖用 21）")
    p.add_argument("--ink-c", type=int, default=None, help="墨線閾值 C（預設自動：柔邊圖用 6）")
    p.add_argument("--fill", default="bloom", choices=["bloom", "wipe"],
                   help="上色方式：bloom 由墨線暈開（預設）/ wipe 由上而下")
    p.add_argument("--paper", default="auto", help="紙底色：auto 取樣插圖背景 / #RRGGBB")
    p.add_argument("--no-pen", action="store_true", help="不畫鉛筆")
    p.add_argument("--pen-scale", type=float, default=0.85)
    p.add_argument("--camera", default="focus", choices=["focus", "off"],
                   help="鏡頭：focus 每個元素推近（預設）/ off 固定全景")
    p.add_argument("--camera-zoom", type=float, default=1.45, help="推近倍率上限")
    p.add_argument("--camera-ease", type=int, default=450, help="鏡頭移動緩動毫秒")
    p.add_argument("--camera-drift", type=float, default=1.04, help="作畫期間的慢推近倍率")
    p.add_argument("--accents", action="store_true", help="開啟收尾點綴（underline/highlight/circle；預設關）")
    p.add_argument("--no-accents", action="store_true", help="（舊旗標）不畫收尾點綴；現在預設就不畫")
    p.add_argument("--no-circles", action="store_true", help="只拿掉 circle 類收尾（保留底線／螢光筆）")
    p.add_argument("--ink-only", action="store_true", help="只畫線稿、不上色（成片停在線稿）")
    p.add_argument("--line-pause", type=int, default=0,
                   help="每個元素線稿畫完後、上色前停頓 N ms（猜謎／教學節奏）")
    p.add_argument("--no-trim", action="store_true", help="不要自動裁掉插圖四周的空白紙邊")
    p.add_argument("--zoom", type=float, default=1.0, help="舞台再放大倍率（>1 可吃一點邊，預設 1.0）")
    p.add_argument("--margin", type=float, default=0.03, help="左右／上方留白比例（預設 0.03）")
    p.add_argument("--sub-band", type=float, default=0.20, help="沒有字幕 cue 時預留的底部字幕帶比例")
    p.add_argument("--srt", default=None, help="SRT 字幕路徑（用於燒錄字幕與對齊時序）")
    p.add_argument("--no-subs", action="store_true", help="有 --srt 但不燒字幕")
    p.add_argument("--sub-pos", default="bottom", choices=["bottom", "top"])
    p.add_argument("--sub-scale", type=float, default=1.0)
    p.add_argument("--sub-font", default=None, help="字幕字型檔（.ttc/.ttf）")
    p.add_argument("--audio", default=None, help="旁白音檔（m4a/mp3/wav），會混入成片")
    p.add_argument("--no-sync", action="store_true", help="不要用 SRT 覆寫元素的 startMs/durationMs")
    p.add_argument("--total-ms", type=int, default=None, help="成片總長（缺省用標註或音檔長度）")
    p.add_argument("--hold-ms", type=int, default=None, help="結尾完整畫面停留（預設 650ms；annotation 有 renderHints.holdMs 時照它）")
    p.add_argument("--force", action="store_true", help="標註驗證有問題仍繼續")
    p.add_argument("--keep-raw", action="store_true", help="保留 mp4v 中間檔")
    p.add_argument("--quiet", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    log = (lambda *a, **k: None) if args.quiet else (lambda m: print(m, flush=True))
    t0 = time.time()

    image = imread_unicode(args.image)
    if image is None:
        print(f"[err] 無法讀取圖片: {args.image}")
        return 1
    ih, iw = image.shape[:2]

    try:
        ann = load_annotation(args.annotation)
    except AnnotationError as e:
        print(f"[err] {e}")
        return 1

    issues = validate_annotation(ann, iw, ih)
    if issues:
        for it in issues:
            print(f"[warn] {it}")
        if not args.force:
            print(f"[err] 標註驗證失敗（{len(issues)} 項）；修正或加 --force 後重試")
            return 2

    # annotation 可帶 renderHints（plan_scenes 會寫）：{noSync: true, holdMs: 0}
    _hints = ann.get("renderHints") or {}
    if args.hold_ms is None:
        args.hold_ms = int(_hints.get("holdMs", 650))
    if _hints.get("noSync"):
        args.no_sync = True

    if getattr(args, "no_circles", False):
        for _e in ann.get("elements", []):
            if str(_e.get("accent", "")).lower() == "circle":
                _e.pop("accent", None)

    cues = load_srt(args.srt) if args.srt else None
    audio_ms = media_duration_ms(args.audio) if args.audio else None

    w, h = parse_size(args.size, args.long_edge, iw, ih)
    total_ms = args.total_ms
    if audio_ms is not None:
        total_ms = max(total_ms or 0, audio_ms)

    cfg = RenderConfig(
        out_w=w, out_h=h, fps=args.fps, paper=args.paper, ink_ratio=args.ink_ratio,
        fill_mode=args.fill, pen=not args.no_pen, pen_scale=args.pen_scale,
        subs=bool(cues) and not args.no_subs, sub_font=args.sub_font,
        sub_scale=args.sub_scale, sub_pos=args.sub_pos, hold_ms=args.hold_ms,
        crf=args.crf, total_ms=total_ms, sync_srt=not args.no_sync,
        camera=args.camera, camera_zoom_max=args.camera_zoom,
        camera_ease_ms=args.camera_ease, camera_drift=args.camera_drift,
        accents=(args.accents and not args.no_accents),
        ink_only=args.ink_only, line_pause_ms=args.line_pause,
        ink_block=args.ink_block, ink_c=args.ink_c,
        trim=not args.no_trim, zoom=args.zoom, margin=args.margin, sub_band=args.sub_band,
    )

    out_path = Path(args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path = out_path.with_name(out_path.stem + ".raw.mp4")

    log("=" * 58)
    log("SketchWeave 白板手繪動畫")
    log("=" * 58)
    log(f"  圖片: {args.image}  ({iw}x{ih})")
    log(f"  輸出: {w}x{h} @ {cfg.fps}fps  上色: {cfg.fill_mode}  "
        f"ink比: {cfg.ink_ratio}  鉛筆: {'開' if cfg.pen else '關'}")
    if cues:
        log(f"  字幕: {len(cues)} 句（{'燒錄' if cfg.subs else '不燒錄'}）")
    if args.audio:
        log(f"  音軌: {args.audio}  （{audio_ms} ms）" if audio_ms else f"  音軌: {args.audio}")

    renderer = Renderer(image, ann, cfg, cues=cues, log=log)
    log(f"  元素: {len(renderer.elements)}  筆畫: {len(renderer.strokes)}  "
        f"總長: {renderer.total_ms} ms")
    for i, el in enumerate(renderer.elements, 1):
        log(f"    {i}. {el.get('label') or el.get('id') or 'el'}  "
            f"start={el['startMs']}ms dur={el['durationMs']}ms")

    stats = renderer.render(raw_path)
    log(f"  渲染完成: {stats['frames_rendered']} 幀 / {stats['duration_ms']} ms"
        f"（{time.time() - t0:.1f}s）")

    final = encode_h264(raw_path, out_path, crf=cfg.crf, audio=args.audio, log=log)
    if not args.keep_raw:
        try:
            raw_path.unlink()
        except OSError:
            pass

    size_mb = final.stat().st_size / (1024 * 1024)
    log(f"  完成: {final}  ({size_mb:.2f} MB, 共 {time.time() - t0:.1f}s)")
    log(f"OUTPUT={final}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
