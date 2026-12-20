**English** | [繁體中文](README.zh-TW.md)

# SketchWeave

A whiteboard hand-drawing animation skill for AI agents: **SRT in → sketch animation out.**

Each element of an illustration is drawn when its subtitle cue arrives — a pencil tip
travels the *skeleton* of the linework stroke by stroke, then colour **blooms out from
the ink lines**. Output is a plain MP4 (vertical or horizontal), optionally with a
narration track and burned-in subtitles.

```
SRT
 │  srtkit.py
 ▼
storyboard (25–35 s per scene)
 │
 ▼
image brief ──▶ image_generate ──▶ vision check ──(off-target)──▶ regenerate
                                        │ pass
                                        ▼
scene-01.png ──▶ autoregion.py ──▶ annotation.json  (+ check image)
                                        │
                                        ▼
                       preview.html  (optional: drag / reorder / retime)
                                        │
                                        ▼
     render.py  (ink → bloom · camera · accents · subtitles · audio)   per scene
                                        │
                                        ▼
        merge.py ──▶ final.mp4 ──▶ checkpauses.py (no dead air) ──▶ checkvideo.py (9:16)
```

## What is different

- **Auto regions** — `autoregion.py` proposes element boxes from ink-density clustering
  (a thin horizon line does not glue separate subjects together). No more guessing
  pixel coordinates by eye; you still reorder / retime in the console.
- **Vertical first** — 9:16 (720×1280 / 1080×1920) is a first-class output. The
  illustration is fitted to a paper stage and a subtitle band is reserved.
- **Bring your own narration + subtitles** — pass `--audio voice.m4a --srt subs.srt`;
  subtitles also *drive* element timing (a matching `subtitle` text aligns the
  element to its cue, −120 ms). The skill does **not** generate voice-over; it
  muxes an existing audio file (the `--srt` workflow works without audio too).
- **Bloom colouring** — colour expands from the ink via a noisy distance field
  (`--fill bloom`), or sweeps top-to-bottom (`--fill wipe`).
- **Procedural pencil** — the tip asset is generated in code (no photo hand, no
  brand marks, no bundled image) and tilts with the stroke direction.
- **Camera focus** — each element gets its own push-in: the camera eases to the
  element's box (`--camera-zoom 1.45` max), drifts slightly while drawing, and
  pulls back to the full frame for the final hold (`--camera off` to disable).
- **Accents (opt-in)** — elements may carry `"accent": "underline" | "highlight" | "circle"`
  and get a hand-drawn flourish after their colour, but **accents are off by default**:
  enable with `--accents` (`--no-circles` drops circles only).
- **Own renderer** — skeletonisation, stroke tracing, stroke ordering (greedy
  nearest-endpoint with reversal), mask invariants, H.264/PyAV, ffmpeg mux.
- **Tests** — `python -m unittest discover -s tests` (19 tests: SRT, schema,
  masking invariant, camera, accents, ink-only/pause, render smoke, auto-region,
  photo-to-lineart, pause scan, merge transition).

The pipeline is self-contained and original: auto regions, vertical layout,
subtitles/audio and bloom fill live in one skill.

## Repository layout

```
SketchWeave/
├─ skill/                       ← copy this folder into your agent's skills dir
│  ├─ SKILL.md                  ← workflow the agent follows
│  ├─ references/image-prompts.md ← illustration prompt template + checklist
│  ├─ references/real-people-photos.md ← real people: licensed photo → sketch
│  ├─ assets/preview.html       ← local preview console (no server)
│  └─ scripts/
│     ├─ wb_common.py           ← schema, scheduling, paper, sizes
│     ├─ wb_strokes.py          ← ink mask → skeleton → strokes → order
│     ├─ wb_pen.py              ← procedural pencil
│     ├─ wb_subs.py             ← SRT parse, subtitle strip painter
│     ├─ wb_render.py           ← core renderer (ink → colour → hold)
│     ├─ render.py              ← CLI: image + annotation → MP4
│     ├─ autoregion.py          ← CLI: auto element boxes + check image
│     ├─ srtkit.py              ← CLI: SRT parse + scene planning
│     ├─ merge.py               ← CLI: concat scenes (page-flip transition)
│     ├─ photo2lineart.py       ← CLI: licensed photo → paper + ink + colour sketch
│     ├─ checkpauses.py         ← CLI: scan the final MP4 for dead air (static runs)
│     ├─ checkvideo.py          ← CLI: pre-publish check (size, SAR/DAR ratio, fps, audio)
│     ├─ plan_scenes.py         ← CLI: final.srt → per-scene srt + annotations + cuts (pacing baked in)
│     └─ prepare_env.py         ← .venv bootstrap
├─ examples/                    ← ready-to-run pack + demo.mp4 (30 s vertical)
│  └─ musk-30s/                 ← 5 scenes: photo sketch + AI pages, annotations, SRT, CREDITS
├─ tests/test_core.py
├─ AGENTS.md / adapters         ← per-agent entry files
└─ LICENSE (MIT)
```

## Install

```bash
git clone https://github.com/HsinPu/SketchWeave.git
cp -r SketchWeave/skill ~/.hermes/skills/creative/sketch-whiteboard     # or your skills dir
# Windows: %LOCALAPPDATA%\hermes\skills\creative\sketch-whiteboard
python SketchWeave/skill/scripts/prepare_env.py      # creates skill/.venv, prints ENV_PY=...
```

Dependencies: `opencv-python`, `numpy`, `Pillow`, `av`. `ffmpeg` is used if present
(H.264 + audio mux); otherwise PyAV encodes video (audio mux needs ffmpeg).

## Quick start

```bash
PY=skill/.venv/Scripts/python.exe          # the ENV_PY printed by prepare_env.py

# 1) SRT → scene plan
$PY skill/scripts/srtkit.py subs.srt --target-sec 30 --min-sec 25 --max-sec 35

# 2) auto element boxes (also writes a numbered check image)
$PY skill/scripts/autoregion.py scene-01.png --out scene-01.annotation.json \
    --preview scene-01-check.png --duration-ms 9000 --max-elements 6

# 3) optional: tweak in the preview console
#    open skill/assets/preview.html in Chrome/Edge → 打開資料夾 → drag / reorder / save

# 4) render vertical short (bring your own narration file + subtitles)
$PY skill/scripts/render.py scene-01.png scene-01.annotation.json scene-01.mp4 \
    --size 9:16 --long-edge 1280 --fps 30 --srt subs.srt --audio voice.m4a

# 5) merge scenes (default: 450 ms page-flip; --transition slide|fade|none also available)
$PY skill/scripts/merge.py --inputs s1.mp4 s2.mp4 --output final.mp4
```

`render.py` prints `OUTPUT=<path>` on the last line.

## Annotation format (`sketch-whiteboard/1`)

```json
{
  "schema": "sketch-whiteboard/1",
  "sceneId": "scene-01",
  "canvas": {"width": 1672, "height": 941},
  "sceneDurationMs": 9000,
  "elements": [
    {
      "id": "el-01", "label": "mountain & little monkey", "sequence": 1,
      "subtitle": "On the monkey mountain, a little monkey sits on top holding a banana.",
      "region": {"x": 0, "y": 107, "width": 727, "height": 605},
      "startMs": 0, "durationMs": 3000,
      "protect": []
    }
  ]
}
```

- `canvas` must equal the image size; `region` / `protect` are integer pixels in that space.
- `sequence` = narrative order (setting → subject → action → reaction), 1..N.
- **Allowed mask** = `region` − later elements' `region` − `protect`; nothing leaks early.
- `subtitle` = the SRT line for this element; with `--srt`, timing snaps to that cue.

## Render options (excerpt)

| flag | default | meaning |
|---|---|---|
| `--size` | `auto` | `auto`, `9:16`, `16:9`, `1:1`, `720x1280` |
| `--long-edge` | `1080` | long edge for `auto` / ratio sizes |
| `--fps` | `30` | frame rate |
| `--ink-ratio` | `0.62` | share of each element spent on the line pass |
| `--ink-block` / `--ink-c` | auto | adaptive-threshold params; auto = `21` / `6` when ink covers <10% of the art (soft-edged art), else `15` / `10` |
| `--fill` | `bloom` | `bloom` (distance field from ink) or `wipe` (top→bottom) |
| `--paper` | `auto` | `auto` = largest border-connected colour region of the illustration |
| `--no-pen` / `--pen-scale` | – | pencil overlay |
| `--camera` | `focus` | `focus` (per-element push-in) or `off` |
| `--camera-zoom` / `--camera-ease` / `--camera-drift` | `1.45` / `450` / `1.04` | zoom cap, easing ms, slow drift |
| `--accents` | – | enable underline/highlight/circle flourishes (off by default) |
| `--no-accents` | – | legacy flag; accents are already off by default |
| `--no-circles` | – | drop only the circle flourish (keep underline / highlight) |
| `--ink-only` | – | line art only, no colour (ends on the line drawing) |
| `--margin` | `0.03` | outer margin fraction (was 0.045) |
| `--no-trim` | – | keep the illustration's blank paper border (default: auto-trim to the artwork bbox) |
| `--zoom` | `1.0` | extra stage zoom (`>1` crops a little, centred) |
| `--sub-band` | `0.20` | fallback subtitle band when there are no SRT cues (otherwise computed from the subtitle block height) |
| `--line-pause` | `0` | ms to hold on the line art before colouring (guess/teach rhythm) |
| `--srt` / `--no-subs` / `--sub-pos` / `--sub-scale` | – | subtitles |
| `--audio` | – | narration file; runtime lengthens to the audio |
| `--crf` | `20` | H.264 quality |

## Tests

```bash
skill/.venv/Scripts/python.exe -m unittest discover -s tests -v
```

## Licence

MIT © 2026 HsinPu, Hermes Agent. All code, assets and rendering logic are original.

## What changed

- **v0.14.2** — docs: `plan_scenes.py` defaults spelled out — `--finish-early 1.0`
  (finish drawing 1 s before the sentence ends), `--lead-cut 0.05`, `--start-early 100`,
  `--tail-pad 0.6` are built in and never need to be passed.
- **v0.14.1** — SKILL.md now has a table of the **flags you always pass**
  (`render.py`: `--size --long-edge --fps --srt`; `merge.py`: `--inputs --output`;
  `checkpauses.py`: `--cuts`; `checkvideo.py`: `--expect`; `plan_scenes.py`: srt/`--work-dir`/
  `--img-dir`/`--canvas`/`--audio`) and a list of what is automatic/default.
- **v0.14.0** — fewer flags: ink thresholds are **auto** (15/10 coverage <10% → 21/6 for
  soft-edged art) and `plan_scenes.py` writes `renderHints` (`noSync`, `holdMs: 0`) into every
  annotation, so `render.py` needs no `--no-sync` / `--hold-ms` / `--ink-block` / `--ink-c`.
  Verified: rendering a paper-puppet scene with zero extra flags reproduces the delivered frame.
- **v0.13.0** — new `skill/scripts/plan_scenes.py`: one cue = one scene; emits per-scene
  `.srt`, `.annotation.json` (frame-aligned pacing: finish 1 s early, cut at next cue −0.05 s),
  `cuts.txt` (for `checkpauses --cuts`) and `manifest.json`; SKILL.md workflow step 1 uses it.
- **v0.12.0** — pacing: finish each element ~1 s before its sentence ends (full picture
  holds ~1.3 s before the page flips; cut = next cue start − 0.05 s) — SKILL.md 一幕一句 rule
  updated; `checkpauses.py` gains `--cuts` / `--hold-max` so intentional end holds are tagged
  `[收尾停頓，預期]` instead of being counted as pauses.
- **v0.11.0** — ratio metadata is written by the pipeline (`setsar=1` in render/merge)
  and checked by the new `skill/scripts/checkvideo.py`: SAR must be 1:1 and DAR must match
  `--expect 9:16|16:9` (a missing SAR made players squash 9:16 videos into a square).
  Delivery now ends with `checkpauses.py` → `checkvideo.py`.
- **v0.10.0** — outline fidelity & timeline fixes: `--ink-block` / `--ink-c` (adaptive-threshold
  params; soft-edged art such as paper-puppet needs `--ink-block 21 --ink-c 6`, otherwise only
  fragments of the outline become ink and drawn outlines look faint); background is now the
  **largest border-connected colour region** (pale areas enclosed by outlines are no longer
  replaced by paper); `--no-sync` no longer stretches a scene to the subtitle end (frame-exact
  manual cuts, no multi-scene drift); bloom start floor 8 %.
- **v0.9.2** — colour bloom progress now follows **covered area** (quantile of the distance
  field) instead of radius, with a 4 % start floor: the colour keeps moving until the last
  frame (big flat colour areas used to finish 0.3–0.8 s early and look frozen).
  Docs note: pass `--paper` explicitly when image corners are coloured paper pieces — auto
  paper sampling turns the whole scene coloured.
- **v0.9.1** — `photo2lineart.py --paper-cut`: real-person photos become a **paper-cut collage
  portrait** (k flat colour paper pieces stacked big→small, each with drop shadow, paper edge
  and grain; `--k`, `--edge`, `--shadow`, `--palette` to snap colours to a paper palette).
  Docs: SKILL.md 真實人物 step 4, `real-people-photos.md` §6, preset C note.
- **v0.9.0** — new style **preset C: paper puppet** (layered scissor-cut paper, drop shadows,
  brad joints, paper grain) in `references/image-prompts.md`, with a generated sample
  (`references/style-samples/preset-c-paper-puppet.jpg`); verified it renders through the
  pipeline (edges drawn from paper edges/shadows, then colour blooms).
- **v0.8.1** — `examples/musk-30s/demo.mp4` is now video-only (audio stream stripped): example
  renders in the repo carry no narration; SKILL.md delivery step notes it.
- **v0.8.0** — accents are now **off by default** (`--accents` to enable); SKILL.md adds a
  **16:9 section** (landscape prompts, `EXTREME CLOSE-UP` for single subjects, don't crop
  portrait photos to 16:9 — use `photo2lineart --size 16:9`, `--sub-scale 1.25` at 720p)
  and the image-prompt / real-people references got landscape notes.
- **v0.7.0** — `examples/` replaced: new `examples/musk-30s/` — a 5-scene, 30 s vertical
  pack (photo sketch + AI pages, annotations, SRT, script, CREDITS, `demo.mp4`) that
  exercises photo2lineart, one-sentence-per-scene, page-flip transitions and the pause
  check. The old procedural demo and the news pack are removed.
- **v0.6.0** — new `skill/scripts/checkpauses.py` (frame-diff scan of the final MP4:
  lists static runs ≥ 250 ms, tail hold excluded, `--strict` for CI) and two SKILL.md
  rules: **one sentence = one scene** (don't stack two cues' elements in one image) and
  a mandatory pause check after rendering.
- **v0.5.2** — `--no-circles` flag: drop circle accents while keeping underline/highlight.
- **v0.5.1** — `photo2lineart.py`: use unicode-safe `imread_unicode` / `imwrite_unicode`
  (Windows paths with Chinese characters used to fail silently).
- **v0.5.0** — real people: new `skill/scripts/photo2lineart.py` (licensed photo →
  paper + ink lines + flat colour, grabCut cutout, `--box-out` element box) and
  `skill/references/real-people-photos.md` (where to find CC0/CC BY photos, how to
  attribute, parameter table, checklist). SKILL.md: use photos instead of AI images
  for real public figures.
- **v0.4.1** — fuller framing: auto-trim to the artwork bbox (default on, `--no-trim` to
  keep the blank border), outer margin 0.045 → 0.03, subtitle band now computed from the
  real subtitle block height instead of a fixed 20 %, new `--zoom` / `--margin` /
  `--sub-band` flags; the illustration guide now says to compose COMPACT and fill the
  frame (drop "generous whitespace").
- **v0.4.0** — `merge.py`: new default `--transition flip` (450 ms) — a real page turn:
  the old page is perspective-squeezed about its left edge with shading, an edge
  highlight and a cast shadow, revealing the next page. Frame-by-frame compositing
  piped into ffmpeg; per-scene timing is unchanged. `slide/fade/wipe/smooth/circle/none`
  still available.
- **v0.3.3** — `merge.py`: scene transitions (`--transition slide|fade|wipe|smooth|circle|none`,
  default `slide` = new page slides in from the right; `--transition-ms 400`). The
  transition borrows time from the previous scene's tail + xfade overlap, so total
  length and per-scene timings are unchanged (narration and subtitles stay in sync).
- **v0.3.2** — refreshed the README flow diagram to the current pipeline (storyboard →
  brief → generate → vision check loop → auto regions → preview → render → merge).
- **v0.3.1** — SKILL.md: new mandatory "illustration check" section — the agent must
  look at every generated image itself, and regenerate (2–3 tries) when it misses the
  checklist.
- **v0.3.0** — `--ink-only` (stop at line art) and `--line-pause MS` (hold on the line
  art before colouring); rewrote the illustration guide into a full agent playbook
  (brief → style presets → prompt → vision checklist → failure table) with preset
  samples in `skill/references/style-samples/`.
- **v0.2.3** — added a ready-to-run example pack (`examples/news-ai-math/`: 3 AI
  illustrations, annotations, SRT) and illustration prompt templates with a checklist
  (`skill/references/image-prompts.md`).
- **v0.2.2** — elements without ink strokes (colour-only art) skip the ink phase
  and bloom in through the noise field instead of sitting blank.
- **v0.2.1** — redesigned procedural pencil (faceted body, rounded eraser, metal
  ferrule, soft shadow; 4× supersampling) and slightly smaller default pen size
  (`--pen-scale 0.85`).
- **v0.2.0** — richer look: per-element camera push-in (`--camera focus`), pen tilt,
  and optional accent flourishes (`"accent": "underline" | "highlight" | "circle"`).
- **v0.1.1** — docs: clarify narration is bring-your-own (the skill muxes an audio
  file, it does not generate voice-over).
- **v0.1.0** — first release: renderer, auto regions, SRT planner, preview console,
  subtitles + audio mux, scene merge, tests.
