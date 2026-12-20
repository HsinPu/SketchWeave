"""SketchWeave 核心測試（stdlib unittest；用 skill/.venv 的 python 跑）。

  skill/.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skill" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import wb_common as C  # noqa: E402
import wb_strokes as K  # noqa: E402
from wb_pen import build_pen  # noqa: E402
from wb_render import RenderConfig, Renderer  # noqa: E402
from wb_subs import Cue, load_font, parse_srt, wrap_text  # noqa: E402
from autoregion import auto_regions, build_annotation  # noqa: E402
from srtkit import group_scenes  # noqa: E402


def make_test_image() -> np.ndarray:
    """淺色紙底 + 兩個分開的主體（左圓、右方），各有色塊。"""
    img = np.full((320, 560, 3), (215, 236, 245), np.uint8)  # BGR 紙底
    cv2.circle(img, (130, 160), 62, (45, 45, 45), 3, cv2.LINE_AA)
    cv2.circle(img, (158, 180), 22, (60, 170, 230), -1, cv2.LINE_AA)
    cv2.rectangle(img, (360, 70), (490, 240), (45, 45, 45), 3)
    cv2.rectangle(img, (392, 110), (458, 200), (100, 190, 110), -1)
    return img


def make_test_ann() -> dict:
    return {
        "schema": C.SCHEMA_VERSION,
        "sceneId": "scene-01",
        "canvas": {"width": 560, "height": 320},
        "sceneDurationMs": 1500,
        "elements": [
            {"id": "el-01", "label": "左", "sequence": 1, "subtitle": "",
             "region": {"x": 40, "y": 60, "width": 190, "height": 210},
             "startMs": 0, "durationMs": 600, "protect": []},
            {"id": "el-02", "label": "右", "sequence": 2, "subtitle": "",
             "region": {"x": 330, "y": 40, "width": 200, "height": 230},
             "startMs": 600, "durationMs": 600, "protect": []},
        ],
    }


class TestSrt(unittest.TestCase):
    def test_parse_basic_bom_crlf(self):
        srt = ("\ufeff1\r\n00:00:00,000 --> 00:00:02,500\r\n第一句。\r\n\r\n"
               "2\r\n00:00:02,600 --> 00:00:05,000\r\n第二句，\r\n換行接續。\r\n")
        cues = parse_srt(srt)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0].start_ms, 0)
        self.assertEqual(cues[0].end_ms, 2500)
        self.assertEqual(cues[1].text, "第二句，換行接續。")
        self.assertEqual(cues[1].dur_ms, 2400)

    def test_group_scenes(self):
        cues = [Cue(i, i * 10000, i * 10000 + 9000, f"句{i}") for i in range(1, 7)]
        scenes = group_scenes(cues, 30, 25, 35)
        self.assertGreaterEqual(len(scenes), 2)
        for s in scenes:
            self.assertLessEqual(s["sceneDurationMs"], 35000 + 1000)

    def test_wrap_text_cjk(self):
        f = load_font(28)
        lines = wrap_text("這是一段很長的中文字幕測試，用來確認會自動換行成兩行。", f, 300)
        self.assertGreaterEqual(len(lines), 2)
        self.assertTrue(all(f.getlength(ln) <= 300 for ln in lines))
        self.assertEqual("".join(lines), "這是一段很長的中文字幕測試，用來確認會自動換行成兩行。")


class TestAnnotation(unittest.TestCase):
    def test_validate_ok(self):
        self.assertEqual(C.validate_annotation(make_test_ann(), 560, 320), [])

    def test_validate_catches_out_of_canvas(self):
        ann = make_test_ann()
        ann["elements"][1]["region"]["x"] = 500
        issues = C.validate_annotation(ann, 560, 320)
        self.assertTrue(any("超出畫布" in s for s in issues))

    def test_validate_catches_bad_sequence(self):
        ann = make_test_ann()
        ann["elements"][0]["sequence"] = 3
        issues = C.validate_annotation(ann, 560, 320)
        self.assertTrue(any("sequence" in s for s in issues))

    def test_schedule_even(self):
        ann = make_test_ann()
        for e in ann["elements"]:
            e["startMs"] = 0
            e["durationMs"] = 0
        els = C.schedule_elements(ann, total_ms=4000, gap_ms=100, lead_ms=100, hold_ms=500)
        self.assertEqual(els[0]["startMs"], 100)
        self.assertGreater(els[1]["startMs"], els[0]["startMs"] + els[0]["durationMs"] - 1)
        self.assertLessEqual(els[-1]["startMs"] + els[-1]["durationMs"], 4000)


class TestStrokes(unittest.TestCase):
    def test_ink_mask_and_skeleton(self):
        img = make_test_image()
        ink = K.ink_mask(img)
        self.assertGreater(int(ink.sum()), 500)
        skel = K.skeletonize(ink)
        self.assertLess(int(skel.sum()), int(ink.sum()))
        strokes = K.prepare_strokes(K.trace_strokes(skel))
        self.assertGreater(len(strokes), 0)
        ordered = K.order_strokes(strokes)
        self.assertEqual(len(ordered), len(strokes))

    def test_pen_asset(self):
        bgra, anchor = build_pen(200)
        self.assertEqual(bgra.shape[2], 4)
        self.assertGreater(int((bgra[..., 3] > 0).sum()), 1000)
        self.assertTrue(0 <= anchor[0] < bgra.shape[1] and 0 <= anchor[1] < bgra.shape[0])


class TestAutoRegion(unittest.TestCase):
    def test_two_blobs(self):
        img = make_test_image()
        regions = auto_regions(img, max_elements=4, min_ink=60, pad=8)
        self.assertEqual(len(regions), 2)
        xs = sorted(r["x"] for r in regions)
        self.assertLess(xs[0], 300)
        self.assertGreater(xs[1], 300)
        ann = build_annotation(img, regions, duration_ms=2000)
        self.assertEqual(C.validate_annotation(ann, img.shape[1], img.shape[0]), [])


class TestRenderer(unittest.TestCase):
    def test_mask_invariant(self):
        img = make_test_image()
        cfg = RenderConfig(out_w=280, out_h=160, fps=10, trim=False)
        r = Renderer(img, make_test_ann(), cfg)
        e1, e2 = r.elements
        allowed = r._allowed_mask(e1, [e2])
        x0, y0, x1, y1 = r._to_canvas_rect(e2["region"])
        self.assertFalse(bool(allowed[max(0, y0):y1, max(0, x0):x1].any()))
        # 自己的區域裡要有可畫像素
        ax0, ay0, ax1, ay1 = r._to_canvas_rect(e1["region"])
        self.assertTrue(bool(allowed[max(0, ay0):ay1, max(0, ax0):ax1].any()))

    def test_paper_is_sampled_from_image(self):
        img = make_test_image()
        cfg = RenderConfig(out_w=280, out_h=160, fps=10)
        r = Renderer(img, make_test_ann(), cfg)
        self.assertEqual(r.paper_hex, "#F5ECD7")  # BGR(215,236,245) → RGB F5ECD7

    def test_camera_view_zooms_small_region(self):
        img = make_test_image()
        cfg = RenderConfig(out_w=280, out_h=160, fps=10, trim=False)
        r = Renderer(img, make_test_ann(), cfg)
        v = r._view_for(r.elements[0])
        self.assertGreater(v[2], 1.0)
        cfg2 = RenderConfig(out_w=280, out_h=160, fps=10, camera="off", trim=False)
        r2 = Renderer(img, make_test_ann(), cfg2)
        self.assertEqual(r2.cam.view(), (140.0, 80.0, 1.0))

    def test_render_with_accents(self):
        img = make_test_image()
        ann = make_test_ann()
        ann["elements"][0]["accent"] = "underline"
        ann["elements"][1]["accent"] = "highlight"
        cfg = RenderConfig(out_w=280, out_h=160, fps=10, pen=False, hold_ms=200, accents=True)
        r = Renderer(img, ann, cfg)
        with tempfile.TemporaryDirectory() as td:
            raw = Path(td) / "raw.mp4"
            stats = r.render(raw)
            self.assertTrue(raw.exists())
            self.assertGreaterEqual(stats["frames_rendered"], 12)
            self.assertEqual(len(r._accents), 2)
        # 預設（accents=False）不畫點綴
        r2 = Renderer(img, ann, RenderConfig(out_w=280, out_h=160, fps=10, pen=False, hold_ms=200))
        self.assertEqual(len(r2._accents), 0)

    def test_render_ink_only_and_line_pause(self):
        img = make_test_image()
        ann = make_test_ann()
        cfg = RenderConfig(out_w=280, out_h=160, fps=10, pen=False, hold_ms=200,
                           ink_only=True, line_pause_ms=300)
        r = Renderer(img, ann, cfg)
        self.assertFalse(bool((r.final_ink == r.final).all()))
        with tempfile.TemporaryDirectory() as td:
            raw = Path(td) / "raw.mp4"
            stats = r.render(raw)
            self.assertTrue(raw.exists())
            self.assertGreaterEqual(stats["frames_rendered"], 12)
        cfg2 = RenderConfig(out_w=280, out_h=160, fps=10, pen=False, hold_ms=200, line_pause_ms=300)
        r2 = Renderer(img, ann, cfg2)
        with tempfile.TemporaryDirectory() as td:
            stats2 = r2.render(Path(td) / "raw.mp4")
            self.assertGreaterEqual(stats2["frames_rendered"], stats["frames_rendered"])

    def test_plan_scenes_pacing(self):
        from plan_scenes import plan, ms_of_frames
        cues = [(0.35, 8.55, "a"), (8.85, 15.35, "b"), (15.65, 18.20, "c")]
        cuts_f, scenes = plan(cues, fps=30, total=18.8, lead_cut=0.05, finish_early=1.0,
                              start_early=0.10)
        self.assertEqual(len(scenes), len(cues))
        # 第一幕：元素在句子結束前 1 秒畫完（收尾停頓 ≥ 1 秒、至少 30 幀）
        s0 = scenes[0]
        self.assertEqual(s0["f1"], cuts_f[1])
        hold0 = (s0["f1"] - s0["f0"]) - s0["fe"]
        self.assertGreaterEqual(hold0, 30)
        # 切點 = 下一句開始 − 0.05s（對齊影格）
        self.assertAlmostEqual(cuts_f[1] / 30.0, 8.80, delta=0.04)
        # 總長 = 1689? 不是；這裡 total 18.8 → 對齊影格
        self.assertEqual(cuts_f[-1], round(18.8 * 30))
        # 短句（2.55s）也要有元素時間（不會負）
        s2 = scenes[2]
        self.assertGreater(s2["fe"] - s2["fs"], 30)
        self.assertEqual(ms_of_frames(30, 30), 1000)

    def test_checkvideo_ratio_helpers(self):
        from checkvideo import _ratio, same_ratio
        self.assertEqual(_ratio("9:16"), (9, 16))
        self.assertIsNone(_ratio(None))
        self.assertTrue(same_ratio("9:16", 720, 1280))
        self.assertTrue(same_ratio("16:9", 1280, 720))
        self.assertFalse(same_ratio("16:9", 720, 1280))
        self.assertFalse(same_ratio(None, 720, 1280))

    def test_background_is_border_connected(self):
        from wb_render import artwork_mask, sample_background
        img = np.full((200, 200, 3), (194, 227, 243), np.uint8)   # 奶油紙底（BGR）
        img[:40, :40] = (60, 70, 220)                              # 左上角紅色紙片
        img[-40:, :60] = (190, 190, 60)                            # 左下角黃色紙片
        cv2.rectangle(img, (80, 80), (120, 120), (60, 60, 60), 2)  # 線框（框內是紙色）
        bg = sample_background(img)
        self.assertLess(int(np.abs(bg.astype(int) - np.array([194, 227, 243])).sum()), 30)
        art = artwork_mask(img, bg)
        self.assertTrue(art[100, 100])    # 框內（封閉的同色區）算 art，不會被換成紙底
        self.assertFalse(art[150, 150])   # 連到邊界的紙底不是 art
        self.assertTrue(art[20, 20])      # 角落的彩色紙片是 art

    def test_render_smoke(self):
        img = make_test_image()
        ann = make_test_ann()
        cues = [Cue(1, 0, 600, "第一句"), Cue(2, 600, 1200, "第二句")]
        cfg = RenderConfig(out_w=280, out_h=160, fps=10, pen=True, subs=True, hold_ms=200)
        r = Renderer(img, ann, cfg, cues=cues)
        with tempfile.TemporaryDirectory() as td:
            raw = Path(td) / "raw.mp4"
            stats = r.render(raw)
            self.assertTrue(raw.exists())
            self.assertGreater(raw.stat().st_size, 1000)
            self.assertGreaterEqual(stats["frames_rendered"], 12)
            cap = cv2.VideoCapture(str(raw))
            ok, frame = cap.read()
            cap.release()
            self.assertTrue(ok)
            self.assertEqual(frame.shape[:2], (160, 280))

    def test_photo_to_lineart(self):
        from photo2lineart import photo_to_lineart
        img = np.full((300, 240, 3), (200, 120, 60), np.uint8)          # 藍背景
        cv2.ellipse(img, (120, 150), (70, 90), 0, 0, 360, (170, 200, 240), -1)  # 臉色
        cv2.rectangle(img, (55, 40), (185, 80), (30, 30, 30), -1)        # 頭髮
        cv2.circle(img, (95, 140), 7, (40, 40, 40), -1)
        cv2.circle(img, (145, 140), 7, (40, 40, 40), -1)
        cv2.ellipse(img, (120, 185), (25, 8), 0, 0, 180, (60, 60, 160), 2)     # 嘴巴
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "p.jpg"
            dst = Path(td) / "o.png"
            cv2.imwrite(str(src), img)
            box = photo_to_lineart(str(src), str(dst), size="9:16", long_edge=320)
            out = cv2.imread(str(dst))
            self.assertEqual(out.shape[:2], (box["canvas"]["height"], box["canvas"]["width"]))
            self.assertTrue(np.allclose(out[2, 2], (215, 235, 245)))     # 紙底色 #F5EBD7（BGR）
            self.assertGreater(int((out.max(axis=2) < 90).sum()), 100)   # 有墨線
            self.assertGreater(box["box"]["width"], 10)
            # --paper-cut：紙偶風（剪紙紙片層疊）照樣出圖、框不變
            dst2 = Path(td) / "o2.png"
            box2 = photo_to_lineart(str(src), str(dst2), size="9:16", long_edge=320,
                                    k=4, paper_cut=True, edge=2, shadow=0.3)
            out2 = cv2.imread(str(dst2))
            self.assertEqual(out2.shape[:2], out.shape[:2])
            self.assertEqual(box2["box"], box["box"])

    def test_checkpauses_detects_static_run(self):
        from checkpauses import scan
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "v.mp4"
            vw = cv2.VideoWriter(str(p), cv2.VideoWriter_fourcc(*"mp4v"), 15, (160, 90))
            for i in range(36):
                img = np.full((90, 160, 3), 240, np.uint8)
                if i < 10:
                    x = 10 + i * 6
                elif i < 26:
                    x = 10 + 9 * 6          # 靜止 16 幀 ≈ 1.07 s
                else:
                    x = 10 + (i - 16) * 6
                cv2.rectangle(img, (x, 20), (x + 20, 60), (30, 30, 30), -1)
                vw.write(img)
            vw.release()
            pauses, total, frames, fps = scan(str(p), thr=0.35, min_ms=400, tail_sec=0.3)
            self.assertEqual(len(pauses), 1)
            self.assertGreater(pauses[0][2], 0.8)

    def test_merge_transition_keeps_timing(self):
        import shutil as _sh
        import subprocess as _sp
        from merge import merge
        if not _sh.which("ffmpeg") or not _sh.which("ffprobe"):
            self.skipTest("ffmpeg/ffprobe not available")
        img = make_test_image()
        ann = make_test_ann()
        cfg = RenderConfig(out_w=280, out_h=160, fps=10, pen=False, hold_ms=200, camera="off")
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            clips = []
            for i in range(2):
                p = td / f"s{i}.mp4"
                Renderer(img, ann, cfg).render(p)
                clips.append(p)
            out = td / "merged.mp4"
            self.assertTrue(merge(clips, out, "slide", 200) and out.exists())

            def _d(x):
                return float(_sp.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                      "-of", "default=nw=1:nk=1", str(x)],
                                     capture_output=True, text=True).stdout.strip())
            # 轉場（xfade）不吃掉總長：合併長度 ≈ 兩幕長度之和
            self.assertAlmostEqual(_d(out), _d(clips[0]) + _d(clips[1]), delta=0.25)


if __name__ == "__main__":
    unittest.main(verbosity=2)
